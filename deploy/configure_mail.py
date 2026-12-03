import getpass
import json
import os
from pathlib import Path
import subprocess
import sys


os.umask(0o077)
home = Path.home() / '.local/share/wxread'
home.mkdir(parents=True, exist_ok=True, mode=0o700)
print('配置 QQ SMTP 发信。授权码只在当前终端隐藏输入，不会回显。')
sender = input('发件 QQ 邮箱地址: ').strip()
if not sender.endswith('@qq.com') or '\n' in sender or '\r' in sender:
    sys.exit('请输入有效的 QQ 邮箱地址')
password = getpass.getpass('SMTP 授权码（不是 QQ 登录密码）: ').strip()
if not password:
    sys.exit('未保存：授权码为空')
temporary = home / 'smtp.tmp'
with temporary.open('w') as stream:
    json.dump({'host': 'smtp.qq.com', 'port': 465, 'security': 'ssl',
               'from': sender, 'username': sender, 'password': password}, stream)
temporary.chmod(0o600)
temporary.replace(home / 'smtp.json')
root = Path(__file__).resolve().parents[1]
result = subprocess.run([str(root / '.venv/bin/python'), str(root / 'daily_runner.py'),
                         'test-mail'])
if result.returncode:
    sys.exit('测试未通过，请核对授权码、SMTP 开关和网络。配置保存在私密文件中。')
print('SMTP 已接收测试邮件，请检查收件箱或垃圾箱。')
