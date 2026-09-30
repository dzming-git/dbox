"""人工停止抑制：用户主动停掉某服务后，看门狗据此跳过自动重启。

写者是服务管理页（src/web/backend/service_ops_core.py，跑在 dbox-web 进程），
读者是看门狗（src/servicebus/watchdog_adapter.py）。文件位置只由本模块解析。
"""
import json
import os
import time

from shared.data_paths import data_root

FILENAME = 'service_suppress.json'
TTL_SEC = 2 * 3600

# <仓库根>：本文件位于 <仓库根>/src/shared/
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def path():
    """抑制文件路径：<数据区>/service_suppress.json。"""
    target = os.path.join(data_root(), FILENAME)
    _migrate(target)
    return target


def read():
    """{服务名: 到期时间戳}，只返回未过期的条目。"""
    try:
        with open(path(), 'r', encoding='utf-8') as f:
            data = json.load(f) or {}
    except Exception:
        return {}
    now = time.time()
    return {k: v for k, v in data.items()
            if isinstance(v, (int, float)) and v > now}


def write(data):
    """整体覆盖写入（调用方负责合并既有条目）。"""
    p = path()
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f)
    os.replace(tmp, p)


def _migrate(target):
    """把旧位置的文件搬到 target。一次性、幂等。

    旧位置有两处：<数据区>/data/（DBOX_DATA_DIR 被当成数据根、多拼了一层 data）
    与 <仓库>/data/（环境变量缺失时落进源码树）。
    """
    if os.path.exists(target):
        return
    for legacy in (os.path.join(data_root(), 'data', FILENAME),
                   os.path.join(_REPO_ROOT, 'data', FILENAME)):
        if os.path.exists(legacy):
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                os.replace(legacy, target)
            except OSError:
                pass
            return
