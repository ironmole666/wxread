# VPS 部署

用户级 systemd 服务，无需 root。代码放在 `~/wxread`，Python 虚拟环境在
`~/wxread/.venv`，安装 requests。将本目录 service/timer 复制到
`~/.config/systemd/user/`。需启用用户 linger（`loginctl show-user "$USER" -p Linger`），
否则退出 SSH 后用户服务不保证运行。

所有时间明确为 Asia/Shanghai：每天 01:07 主任务，03:17 至 21:17 每两小时
失败补试；一旦当天成功落盘，后续补试跳过。文件锁防止本机重叠。
每分钟独立检查通知，19:00 无当天成功记录则创建告警；重启后补检查。
单次阅读最长 150 分钟，systemd 155 分钟兜底终止整个进程组。

配置和状态位于 `~/.local/share/wxread`，目录权限 700，文件权限 600：

- `reading.json`：JSON 对象，含 `WXREAD_CURL_BASH` 和 `READ_NUM`（1..240）。
- `smtp.json`：参见 `smtp.example.json`，仅允许验证证书的 SSL 或 STARTTLS；
  QQ 邮箱需要 SMTP 授权码，不是登录密码。收件人为 youknowwho_1024@qq.com。
  可在 SSH 终端运行 `~/wxread/.venv/bin/python ~/wxread/deploy/configure_mail.py`
  隐藏输入授权码并发送测试邮件。
- `enabled`：配置验证并完成旧调度切换后，创建此空文件才允许阅读。
- `migration.json`：可选的一次性交接记录，含 `run_id`；交接任务未结束时
  不启动 VPS 阅读，读取公开 GitHub job/step 成功时间导入当日成功记录。
  API 不可用时延后阅读，不盲目重复执行；每五分钟最多核对一次。
- `success-YYYY-MM-DD.json`：完成时按北京时间日期记成功，含邮件状态。
- `alert-YYYY-MM-DD.json`：19:00 后首次检查无成功时建立，含邮件状态。
- `reading-*.log`：私密日志，启动任务时清理超过 14 天的旧日志。

启用：

```sh
systemctl --user daemon-reload
systemctl --user enable --now wxread-read.timer wxread-notify.timer
systemctl --user list-timers 'wxread-*'
~/wxread/.venv/bin/python ~/wxread/daily_runner.py test-mail
~/wxread/.venv/bin/python ~/wxread/daily_runner.py status
```

邮件失败会独立重试，不重跑已成功的阅读。SMTP 接受不等于已送达收件箱；
请确认测试邮件、垃圾箱及发件额度。SMTP 接收后、状态落盘前宕机可能导致
重复通知；阅读期间宕机后重试也可能部分重复计时，不能承诺严格 exactly-once。
服务器断电、网络中断、登录态失效都可能导致任务失败；本机告警无法在整台
服务器离线时发送，需要更高可靠性应另设外部监控。

切换前等待 GitHub 当前阅读结束，并将已核实的当日成功记录导入，避免重复。
仓库变量 `EXECUTION_BACKEND=vps` 可暂停 GitHub 非强制任务；保留手动 force
作为应急工具，强制运行可能重复。服务器维护期间不要同时开启两个独立调度。
