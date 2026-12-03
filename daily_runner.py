import argparse
import fcntl
import json
import logging
import os
from pathlib import Path
import smtplib
import ssl
import subprocess
import sys
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
HOME = Path(os.getenv('WXREAD_HOME', Path.home() / '.local/share/wxread'))
ZONE = ZoneInfo('Asia/Shanghai')
RECIPIENT = 'youknowwho_1024@qq.com'


def now():
    return datetime.now(ZONE)


def load(path, default=None):
    if not path.exists():
        return {} if default is None else default
    return json.loads(path.read_text())


def save(path, data):
    temporary = path.with_suffix('.tmp')
    with temporary.open('w') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def lock(name):
    handle = (HOME / name).open('a')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def send_mail(settings, subject, body):
    message = EmailMessage()
    message['From'] = settings['from']
    message['To'] = RECIPIENT
    message['Subject'] = subject
    message.set_content(body)
    context = ssl.create_default_context()
    mode = settings.get('security', 'ssl')
    if mode not in ('ssl', 'starttls'):
        raise ValueError('SMTP security must be ssl or starttls')
    factory = smtplib.SMTP_SSL if mode == 'ssl' else smtplib.SMTP
    arguments = {'timeout': 30}
    if mode == 'ssl':
        arguments['context'] = context
    with factory(settings['host'], int(settings.get('port', 465)), **arguments) as client:
        if mode == 'starttls':
            client.starttls(context=context)
        client.login(settings['username'], settings['password'])
        if client.send_message(message):
            raise RuntimeError('SMTP recipient rejected')


def migration_ready():
    path = HOME / 'migration.json'
    migration = load(path)
    if not migration or migration.get('resolved'):
        return True
    handle = lock('migration.lock')
    if handle is None:
        return False
    with handle:
        migration = load(path)
        if migration.get('resolved'):
            return True
        current = now()
        if current.timestamp() - migration.get('checked_at', 0) < 300:
            return False
        migration['checked_at'] = current.timestamp()
        save(path, migration)
        run_id = int(migration['run_id'])
        request = urllib.request.Request(
            f'https://api.github.com/repos/ironmole666/wxread/actions/runs/{run_id}/jobs?per_page=100',
            headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'wxread-vps'})
        with urllib.request.urlopen(request, timeout=30) as response:
            jobs = json.load(response)['jobs']
        for job in jobs:
            for step in job.get('steps', []):
                if step['name'] != 'Run deployment script' or step.get('conclusion') != 'success':
                    continue
                completed = datetime.fromisoformat(step['completed_at'].replace('Z', '+00:00')).astimezone(ZONE)
                day = completed.date().isoformat()
                success = HOME / f'success-{day}.json'
                if not success.exists():
                    save(success, {'date': day, 'completed_at': completed.isoformat(),
                                   'read_num': migration.get('read_num', 120),
                                   'source': f'GitHub migration run {run_id}'})
                migration['resolved'] = True
            if job['name'] == 'deploy' and job['status'] == 'completed':
                migration['resolved'] = True
        save(path, migration)
        return migration.get('resolved', False)


def notify(test=False):
    if not test:
        try:
            migration_ready()
        except Exception as error:
            logging.error('Legacy run synchronization failed (%s)', type(error).__name__)
    handle = lock('mail.lock')
    if handle is None:
        return
    with handle:
        settings = load(HOME / 'smtp.json')
        if not settings:
            raise ValueError('Missing private smtp.json configuration')
        if test:
            send_mail(settings, 'wxread 邮件部署测试',
                      f'服务器邮件通道测试。北京时间：{now().isoformat()}')
            logging.info('Test email accepted by SMTP server')
            return
        current = now()
        today = current.date().isoformat()
        success = HOME / f'success-{today}.json'
        alert = HOME / f'alert-{today}.json'
        if current.hour >= 19 and not success.exists() and not alert.exists():
            save(alert, {'date': today, 'created_at': current.isoformat()})
        for path in sorted(HOME.glob('*.json')):
            if not path.name.startswith(('success-', 'alert-')):
                continue
            record = load(path)
            if record.get('mail_sent_at'):
                continue
            if path.name.startswith('success-'):
                subject = f"wxread {record['date']} 自动阅读成功"
                body = (f"北京时间 {record['completed_at']} 已成功完成自动阅读。\n"
                        f"目标阅读次数：{record.get('read_num', '见运行记录')}\n"
                        f"来源：{record.get('source', 'VPS')}\n")
            else:
                subject = f"【告警】wxread {record['date']} 未执行成功"
                body = (f"北京时间 {record['created_at']} 检查时，尚无当天成功记录。\n"
                        '可能尚未启动、仍在执行或已失败，请检查服务器。\n'
                        '如果之后恢复成功，将另发成功邮件。')
            try:
                send_mail(settings, subject, body)
            except Exception as error:
                logging.error('Mail delivery failed (%s); retry on next timer',
                              type(error).__name__)
                continue
            record['mail_sent_at'] = now().isoformat()
            save(path, record)
            logging.info('SMTP accepted notification: %s', path.name)


def read():
    if not migration_ready():
        logging.info('Legacy GitHub reading still active; defer VPS reading')
        return
    handle = lock('reading.lock')
    if handle is None:
        logging.info('Reading already running; skip')
        return
    with handle:
        today = now().date().isoformat()
        if (HOME / f'success-{today}.json').exists():
            logging.info('Today already successful; skip')
            return
        settings = load(HOME / 'reading.json')
        count = int(settings.get('READ_NUM', '120'))
        if count < 1 or count > 240 or not settings.get('WXREAD_CURL_BASH'):
            raise ValueError('Valid reading credentials and READ_NUM 1..240 required')
        environment = os.environ.copy()
        environment.update({key: str(value) for key, value in settings.items()})
        environment['READ_NUM'] = str(count)
        environment['PYTHONUNBUFFERED'] = '1'
        environment['PUSH_METHOD'] = ''
        started = now()
        log = HOME / f"reading-{started.strftime('%Y%m%d-%H%M%S')}.log"
        for old_log in HOME.glob('reading-*.log'):
            if old_log.stat().st_mtime < started.timestamp() - 14 * 86400:
                old_log.unlink()
        logging.info('Reading started; private log: %s', log.name)
        with log.open('w') as output:
            result = subprocess.run([sys.executable, str(ROOT / 'main.py')], cwd=ROOT,
                                    env=environment, stdout=output,
                                    stderr=subprocess.STDOUT, timeout=9000)
        if result.returncode:
            raise RuntimeError(f'Reading failed with exit code {result.returncode}')
        completed = now()
        completed_day = completed.date().isoformat()
        save(HOME / f'success-{completed_day}.json', {
            'date': completed_day, 'started_at': started.isoformat(),
            'completed_at': completed.isoformat(), 'read_num': count, 'source': 'VPS',
        })
        logging.info('Daily reading success persisted')


def main():
    os.umask(0o077)
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['read', 'notify', 'test-mail', 'status'])
    args = parser.parse_args()
    try:
        if args.command == 'read':
            read()
        elif args.command in ('notify', 'test-mail'):
            notify(test=args.command == 'test-mail')
        else:
            today = now().date().isoformat()
            print(json.dumps({'date': today,
                              'reading_configured': (HOME / 'reading.json').exists(),
                              'smtp_configured': (HOME / 'smtp.json').exists(),
                              'success': load(HOME / f'success-{today}.json')},
                             ensure_ascii=False, indent=2))
    except Exception as error:
        logging.error('Operation failed (%s); see private configuration/logs',
                      type(error).__name__)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
