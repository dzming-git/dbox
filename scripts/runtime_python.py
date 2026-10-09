# -*- coding: utf-8 -*-
"""统一解析「dbox 服务应当用哪个 Python 解释器」——本模块是唯一出处。

2026-10-09「环境不唯一」故障的实测结论（决定了下面的规则）
==========================================================

现象：全机同时有 3 种解释器在跑服务；同一服务会出现**两份同名实例**；
`dbox-extensions` 报 `No module named 'x_client_transaction'` 与
`No module named 'bs4'`，X 插件因此拿不到反爬令牌、搜索被 X 拒 **404**
（错误又被下游归类成「Cookie 失效」，把排查带偏）。

两个根因，都已复现：

**① 用 venv 解释器注册服务 → 会多出一个跑在 venv 的 base_prefix 上的 worker。**
   受控对照：同一个 `src/cache/main.py`，注册到 `C:\\Python314` 时**单进程** ✓；
   注册到 venv 时，venv 进程会再起一个 `base_prefix`（= 该 venv 的基底，本机为
   Python 3.11）的同名进程，**真正监听端口的是后者**。该项目下 venv 的
   `include-system-site-packages=false`，所以那个 worker **看不到 venv 里的包**。
   审计钩子实验显示这次 spawn **不经过 `subprocess`/`os.exec`**（无审计事件），
   因此不能靠文本搜索定位——唯一稳的做法是**不要让服务跑在 venv 里**。

**② NSSM 服务以 LocalSystem 运行，看不到「用户级」site-packages。**
   `pip install --user`（或 pip 因目录不可写而落到用户级）装的包，服务读不到，
   表现为功能静默降级。本机实测：机器级 47 个分发包可见 ✓，而
   `beautifulsoup4` / `soupsieve` / `pywin32` 只在
   `%APPDATA%\\Python\\Python314\\site-packages` → **服务里 import 不到**，
   而 `bs4` 正是 X 令牌生成器的依赖。

规则
====
1. 服务用**非 venv 的解释器**启动（本机 = `C:\\Python314\\python.exe`）；
2. 依赖装到该解释器的**机器级** site-packages，**不要用 `--user`**；
3. 允许 `DBOX_PYTHON` 显式覆盖（换机器 / 换路径时用）；
4. 发现「当前在 venv 里」、「关键包不可见」这两类情况时**大声报警**，不静默降级。
"""
import os
import sys
from pathlib import Path

#: 服务启动前必须能 import 的包（缺了会静默降级或直接报 404 类故障）
CRITICAL_IMPORTS = ('zmq', 'flask', 'werkzeug', 'requests', 'bs4', 'PIL', 'psutil', 'authlib')

IS_WINDOWS = os.name == 'nt'


def _warn(msg, log=None):
    if log:
        try:
            log(msg)
            return
        except Exception:
            pass
    print(msg, file=sys.stderr)


def is_in_venv() -> bool:
    """当前解释器是否位于 venv / virtualenv 内。"""
    return sys.prefix != sys.base_prefix


def user_site_dir():
    """用户级 site-packages 路径（服务看不到的那个）；取不到返回 None。"""
    try:
        import site
        p = site.getusersitepackages()
        if isinstance(p, (list, tuple)):
            p = p[0] if p else None
        return p
    except Exception:
        return None


def shadowed_by_user_site(module_names=None):
    """返回「只在用户级 site-packages 里、机器级没有」的包名列表。

    这类包服务（LocalSystem）读不到 —— 本次故障的第二根因。
    """
    names = tuple(module_names or CRITICAL_IMPORTS)
    user_dir = user_site_dir()
    if not user_dir or not os.path.isdir(user_dir):
        return []
    machine_dirs = []
    try:
        import site
        machine_dirs = [d for d in site.getsitepackages()
                        if d and d.lower().endswith('site-packages') and os.path.isdir(d)]
    except Exception:
        machine_dirs = []

    def exists_in(dirs, name):
        for d in dirs:
            if os.path.exists(os.path.join(d, name)) or os.path.exists(os.path.join(d, name + '.py')):
                return True
        return False

    out = []
    for n in names:
        if os.path.exists(os.path.join(user_dir, n)) and not exists_in(machine_dirs, n):
            out.append(n)
    return out


def resolve_service_python(repo_root=None, log=None) -> str:
    """服务应使用的解释器路径。

    1. `DBOX_PYTHON` 显式覆盖；
    2. 否则用**当前解释器**（即你在哪个解释器里装好了依赖、就用它跑安装）；
    3. 若当前是 venv，报警（见模块头 ①）；
    4. 若关键包只在用户级，报警（见模块头 ②）。
    """
    override = os.environ.get('DBOX_PYTHON')
    if override:
        if Path(override).is_file():
            return override
        _warn('[runtime] DBOX_PYTHON=%s 不存在，已忽略' % override, log)

    exe = sys.executable

    if is_in_venv():
        _warn('[runtime] 警告：当前解释器在 venv 内（%s）。' % sys.prefix, log)
        _warn('[runtime] venv 注册的服务会另起一个跑在其 base_prefix（%s）上的进程，'
              '而那里看不到 venv 的包 —— 实测会导致插件缺依赖、功能静默降级。' % sys.base_prefix, log)
        _warn('[runtime] 建议改用服务实际使用的解释器运行安装，例如 C:\\Python314\\python.exe；'
              '或用 DBOX_PYTHON 显式指定。', log)

    shadowed = shadowed_by_user_site()
    if shadowed:
        _warn('[runtime] 警告：这些包只装在用户级 site-packages（%s）：%s'
              % (user_site_dir(), ', '.join(shadowed)), log)
        _warn('[runtime] NSSM 服务以 LocalSystem 运行，看不到用户级包；'
              '请用 `python -m pip install --ignore-installed <包名>` 装到机器级 site-packages。', log)

    return exe


def check_runtime(log=None) -> dict:
    """服务启动自检：解释器种类 / 关键包可见性。返回诊断字典（不抛异常）。"""
    import importlib
    missing = []
    for n in CRITICAL_IMPORTS:
        try:
            importlib.import_module(n)
        except Exception:
            missing.append(n)
    report = {
        'executable': sys.executable,
        'in_venv': is_in_venv(),
        'base_prefix': sys.base_prefix,
        'user_site': user_site_dir(),
        'missing': missing,
        'shadowed_by_user_site': shadowed_by_user_site(),
    }
    if report['in_venv']:
        _warn('[runtime] 检查：服务跑在 venv 内 —— 见 runtime_python 模块头 ①。', log)
    if missing:
        _warn('[runtime] 检查：缺少关键包：%s' % ', '.join(missing), log)
    if report['shadowed_by_user_site']:
        _warn('[runtime] 检查：这些包只在用户级、服务看不到：%s'
              % ', '.join(report['shadowed_by_user_site']), log)
    return report


if __name__ == '__main__':
    rep = check_runtime()
    for k, v in rep.items():
        print('%-24s %s' % (k, v))
