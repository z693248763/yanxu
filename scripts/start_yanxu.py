"""Start a private local host; provision its first operator from the terminal only."""
import getpass
import os
from pathlib import Path
import webbrowser
import threading
import research_memory as store

def setup():
    with store.connect() as c:
        if c.execute('SELECT 1 FROM console_owner').fetchone():return
    print('首次启动：请在主机上创建管理员账号。已有账号可直接验证密码。')
    while True:
        try:
            name=input('管理员账号：').strip()
            password=getpass.getpass('独立密码（至少10位，输入时不显示）：')
            with store.connect() as c:
                existing=c.execute('SELECT id FROM users WHERE username=?',(name,)).fetchone()
            if not existing:
                if password!=getpass.getpass('再次输入密码：'):raise ValueError('两次密码不同')
                store.account_create(dict(username=name,password=password),private_only=True)
            token,user=store.login(dict(username=name,password=password))
            store.logout(token)
            with store.connect() as c:
                c.execute('INSERT INTO console_owner VALUES(1,?)',(user['id'],))
            print('管理员已就绪。登录后可使用主机 API 和组内知识库。')
            return
        except ValueError as exc:print(str(exc))

if __name__=='__main__':
    import runpy
    setup()
    port=int(os.environ.get('RESEARCH_PORT','4173'))
    def visit():
        import time,urllib.request
        for _ in range(50):
            time.sleep(0.4)
            try:
                url=f'http://127.0.0.1:{port}/'
                with urllib.request.urlopen(url,timeout=1) as r:
                    if '研序' not in r.read().decode('utf8'):continue
                webbrowser.open(url);return
            except OSError:pass
    threading.Thread(target=visit,daemon=True).start()
    runpy.run_path(str(Path(__file__).with_name('eval_service.py')),run_name='__main__')
