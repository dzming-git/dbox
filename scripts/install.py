#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Dbox 服务安装脚本（简化版）

功能：
  1. 直接在源码目录注册 NSSM 服务（支持热加载）
  2. 不拷贝文件，开发和运行路径一致
  3. 支持 --dev 模式（开发模式）和 --prod 模式（生产模式）

用法：
  python scripts/install.py --dev          # 开发模式：启用热加载，设置 DBOX_DEV_MODE=1
  python scripts/install.py --prod         # 生产模式：不启用热加载，设置 DBOX_SERVICE_MODE=1
  python scripts/install.py --update       # 更新服务配置
  python scripts/install.py --uninstall    # 卸载服务
"""

import os
import sys
import json
import argparse
import subprocess
import logging
from datetime import datetime
from pathlib import Path

# ============================================================
# 配置
# ============================================================

# 源码目录（本脚本上一级）
SOURCE_DIR = Path(__file__).parent.parent.resolve()

# 服务定义
NSSM_SERVICES = {
    'web': {
        'service_name': 'dbox-web',
        'display_name': 'Dbox Web服务',
        'description': 'Dbox Web API服务 - 提供视频管理、标签管理等API接口',
        'entry': 'src/web/main.py',
        'port': 8080,
        'log_prefix': 'web',
    },
    'downloader': {
        'service_name': 'dbox-downloader',
        'display_name': 'Dbox 资源下载器',
        'description': 'Dbox 独立下载器服务 - 外部脚本执行（与主服务解耦，崩溃不影响主服务）',
        'entry': 'src/downloader/main.py',
        'port': 8092,
        'log_prefix': 'downloader',
    },
    'extensions': {
        'service_name': 'dbox-extensions',
        'display_name': 'Dbox 拓展管理宿主',
        'description': 'Dbox 拓展管理宿主 - 外部脚本执行引擎/脚本管理/UI扩展/CodeBuddy/凭证保险库（与主服务完全解耦，8093）',
        'entry': 'src/extensions_host/app.py',
        'port': 8093,
        'log_prefix': 'extensions',
    },
    'bus': {
        'service_name': 'dbox-bus',
        'display_name': 'Dbox 服务总线',
        'description': 'Dbox 服务总线代理 - 所有内部服务通信中枢',
        'entry': 'configs/services/busbroker.py',
        'port': None,
        'log_prefix': 'bus',
    },
    'servicemgr': {
        'service_name': 'dbox-servicemgr',
        'display_name': 'Dbox 服务管理',
        'description': 'Dbox 服务管理守护进程 - 定期扫描和监控 dbox-* 服务状态',
        'entry': 'configs/services/servicemgrd.py',
        'port': None,
        'log_prefix': 'servicemgr',
    },
    'watchdog': {
        'service_name': 'dbox-watchdog',
        'display_name': 'Dbox 服务看门狗',
        'description': 'Dbox 服务看门狗 - 定时 ping 各服务总线，不可达则自动重启，多次失败则告警',
        'entry': 'configs/services/watchdogd.py',
        'port': None,
        'log_prefix': 'watchdog',
    },
    'thumbnail': {
        'service_name': 'dbox-thumbnail',
        'display_name': 'Dbox 缩略图服务',
        'description': 'Dbox 缩略图微服务 - 封面生成器守护进程（通过服务总线）',
        'entry': 'configs/services/thumbnaild.py',
        'port': None,
        'log_prefix': 'thumbnail',
    },
    'webui': {
        'service_name': 'dbox-webui',
        'display_name': 'Dbox WebUI服务',
        'description': 'Dbox WebUI前端服务 - 提供Vue3前端界面',
        'entry': 'configs/services/webui_service.py',
        'port': 5173,
        'log_prefix': 'webui',
    },
    'resource': {
        'service_name': 'dbox-resource',
        'display_name': 'Dbox 资源管理服务',
        'description': 'Dbox 资源管理微服务 - 负责资源库扫描、文件监控、索引管理',
        'entry': 'src/resource/main.py',
        'port': None,
        'log_prefix': 'resource',
    },
    'user': {
        'service_name': 'dbox-userd',
        'display_name': 'Dbox 用户管理服务',
        'description': 'Dbox 用户管理微服务 - 负责用户增删改查和认证',
        'entry': 'src/user/main.py',
        'port': None,
        'log_prefix': 'user',
    },
    'system': {
        'service_name': 'dbox-systemd',
        'display_name': 'Dbox 系统监控服务',
        'description': 'Dbox 系统监控服务 - 监控 CPU、内存、磁盘等系统资源',
        'entry': 'src/system/main.py',
        'port': None,
        'log_prefix': 'system',
    },
    'history': {
        'service_name': 'dbox-historyd',
        'display_name': 'Dbox 播放历史服务',
        'description': 'Dbox 播放历史服务 - 记录播放进度、支持断点续播',
        'entry': 'src/history/main.py',
        'port': None,
        'log_prefix': 'history',
    },
    'collection': {
        'service_name': 'dbox-collectiond',
        'display_name': 'Dbox 收藏夹服务',
        'description': 'Dbox 收藏夹服务 - 用户收藏视频、组织播放列表',
        'entry': 'src/collection/main.py',
        'port': None,
        'log_prefix': 'collection',
    },
    'search': {
        'service_name': 'dbox-searchd',
        'display_name': 'Dbox 搜索服务',
        'description': 'Dbox 搜索服务 - 全文搜索、视频标签和描述检索',
        'entry': 'src/search/main.py',
        'port': None,
        'log_prefix': 'search',
    },
    'cache': {
        'service_name': 'dbox-cached',
        'display_name': 'Dbox 缓存管理服务',
        'description': 'Dbox 缓存管理服务 - 统一接管并治理各拓展的媒体/资源磁盘缓存（容量上限/远程清理/启动迁移）',
        'entry': 'src/cache/main.py',
        'port': None,
        'log_prefix': 'cached',
    },
    'scheduler': {
        'service_name': 'dbox-scheduler',
        'display_name': 'Dbox 脚本调度器',
        'description': 'Dbox 通用脚本轮询调度器 - 扫描 extensions/scripts 中声明 poll 触发的脚本并周期执行',
        'entry': 'scripts/poll_scheduler.py',
        'port': None,
        'log_prefix': 'scheduler',
    },
}

# ============================================================
# 日志
# ============================================================

logging.basicConfig(
    format='%(message)s',
    level=logging.INFO,
)
log = logging.getLogger('installer')


# ============================================================
# 工具函数
# ============================================================

def get_version(source_dir: Path) -> str:
    """读取版本号"""
    ver_file = source_dir / 'VERSION'
    if ver_file.exists():
        return ver_file.read_text(encoding='utf-8').strip()
    return '2.0.0'


def get_config_dir() -> Path:
    """用户配置目录（与 backend.paths.get_user_config_dir 同规则）。

    安装记录要落在**用户数据/配置区**而不是源码目录：服务是直接从源码目录运行的，
    把记录写进源码目录会在换目录/重装时丢失，也就失去了「首次安装时间」的意义。
    """
    env = os.environ.get('DBOX_USER_CONFIG_DIR')
    if env:
        return Path(env)
    root = os.environ.get('DBOX_DATA_ROOT') or (r'C:\ProgramData\Dbox' if os.name == 'nt' else '/var/lib/Dbox')
    return Path(root) / 'config'


def guess_first_install_time() -> str | None:
    """推断首次安装时间（仅用于「老安装补记」）。

    安装记录是后来才加的，老安装没有 install_info.json。此时不能把 install_time
    记成「这一次运行的时刻」——那不是首次安装时间。主数据库的创建时间≈首次运行
    时间，是可用且诚实的近似（与 backend.system_info 的兜底口径一致）。
    """
    root = os.environ.get('DBOX_DATA_ROOT') or (r'C:\ProgramData\Dbox' if os.name == 'nt' else '/var/lib/Dbox')
    db = Path(root) / 'data' / 'databases' / 'dbox.db'
    try:
        if db.is_file():
            return datetime.fromtimestamp(db.stat().st_ctime).replace(microsecond=0).isoformat()
    except Exception:
        pass
    return None


def record_install_info(source_dir: Path) -> dict:
    """记录/更新安装信息（后台「版本信息」卡片的数据源）。

    历史上这张卡片读 systemInfo.install.*，但**后端从未产出过 install 字段**，
    三项（安装时间 / 来源目录 / 升级状态）一直是空白死 UI。这里给它一个真实数据源：

      - 首次安装：写入 install_time / source_dir / version
      - 再次安装且版本变化：保留原 install_time，记录 updated_at / previous_version /
        update_count，「升级状态」据此为真

    返回最终的安装信息字典（失败只记日志，不影响安装流程）。
    """
    cfg_dir = get_config_dir()
    info_file = cfg_dir / 'install_info.json'
    version = get_version(source_dir)
    now = datetime.now().replace(microsecond=0).isoformat()

    info: dict = {}
    if info_file.exists():
        try:
            info = json.loads(info_file.read_text(encoding='utf-8')) or {}
        except Exception as e:
            log.warning(f'  安装信息文件损坏，将重建: {e}')
            info = {}

    if not info.get('install_time'):
        # 老安装补记：不能用「本次运行时刻」冒充首次安装时间
        info['install_time'] = guess_first_install_time() or now
        if not info.get('version'):
            info['estimated'] = True
    # 字段始终齐全，前端/后端不必区分「首次记录」与「升级过」
    info.setdefault('update_count', 0)
    info.setdefault('previous_version', None)
    if version != info.get('version'):
        # 版本变化 = 一次升级（首次写入时 version 为空，不算升级）
        if info.get('version'):
            info['previous_version'] = info.get('version')
            info['updated_at'] = now
            info['update_count'] = int(info.get('update_count') or 0) + 1
        info['version'] = version
    info['source_dir'] = str(source_dir)
    info['is_update'] = bool(info.get('update_count'))

    try:
        cfg_dir.mkdir(parents=True, exist_ok=True)
        tmp = info_file.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(info_file)
        log.info(f'  安装信息: {info_file}')
    except Exception as e:
        log.warning(f'  写入安装信息失败（不影响安装）: {e}')
    return info


def find_python_exe() -> str:
    """查找服务应使用的 Python 可执行文件（用于注册 NSSM 服务）。

    统一交给 `scripts/runtime_python` 决策：用**当前解释器**（即你在哪个解释器里装好了
    依赖，就用它跑安装），可用 `DBOX_PYTHON` 覆盖；发现「在 venv 内」或「关键包只装在
    用户级 site-packages」会**报警**。

    历史教训（2026-10-09 修复）：此处原本是「若当前处于 venv，则回退到 base（系统）
    Python」，注释称「服务实际跑在系统 Python、依赖装在那里」。该前提不成立，且后来
    反向的「一律用 venv」也不成立 —— **venv 注册的服务会另起一个跑在 venv 的
    base_prefix 上的 worker，那里看不到 venv 的包**（实测缺 x_client_transaction 与 bs4
    → X 搜索被拒 404）。另一条：服务以 LocalSystem 运行，看不到用户级 site-packages。
    详见 runtime_python 模块头部说明。
    """
    scripts_dir = str(Path(__file__).resolve().parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from runtime_python import resolve_service_python
    return resolve_service_python(SOURCE_DIR, log=log.warning)


def find_nssm() -> str | None:
    """查找 nssm.exe 路径"""
    # 1. PATH 中
    try:
        result = subprocess.run(
            ['nssm', 'version'],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            return 'nssm'
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    # 2. 常见安装路径
    common_paths = [
        r'C:\nssm\win64\nssm.exe',
        r'C:\nssm\nssm.exe',
        r'C:\tools\nssm\nssm.exe',
        r'C:\Program Files\nssm\nssm.exe',
    ]
    for p in common_paths:
        if os.path.exists(p):
            return p

    return None


# ============================================================
# 核心：注册 NSSM 服务
# ============================================================

def resolve_log_dir(source_dir: Path) -> Path:
    """服务日志目录：平台数据根下的 logs，**不是项目目录**。

    NSSM 的 AppStdout/AppStderr 以前写 <源码目录>/data/logs —— 实测攒到 4.3GB，
    还随代码一起搬家。这里复用平台的统一解析（shared/data_paths），规则与
    backend.paths / liblog 一致：DBOX_LOG_DIR → <数据根>/logs。
    """
    try:
        sys.path.insert(0, str(source_dir / 'src'))
        from shared.data_paths import logs_dir
        return Path(logs_dir())
    except Exception as e:
        # 极端情况下退回公共数据区的 logs（仍然不落项目目录）
        root = os.environ.get('DBOX_DATA_ROOT') or (r'C:\ProgramData\Dbox' if os.name == 'nt' else '/var/lib/Dbox')
        log.warning(f'  解析日志目录失败（{e}），回退到 {root}')
        return Path(root) / 'data' / 'logs'


def register_nssm_services(source_dir: Path, nssm_exe: str, dev_mode: bool, services: list[str] | None = None):
    """
    使用 NSSM 注册服务，工作目录指向源码目录。

    Args:
        source_dir:  源码目录
        nssm_exe:    nssm 可执行文件路径
        dev_mode:    是否为开发模式
        services:    需要安装的服务 key 列表，None 表示全部
    """
    mode_str = "开发模式（热加载）" if dev_mode else "生产模式"
    log.info(f'\n[注册服务] 模式: {mode_str}')
    log.info(f'  源码目录: {source_dir}')

    python_exe = find_python_exe()
    log.info(f'  Python: {python_exe}')

    log_dir = resolve_log_dir(source_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    keys_to_install = services or list(NSSM_SERVICES.keys())

    results = {}
    for key in keys_to_install:
        svc = NSSM_SERVICES.get(key)
        if not svc:
            log.warning(f'  Unknown service key: {key}, skip')
            continue

        service_name = svc['service_name']
        entry_script = source_dir / svc['entry']
        log_prefix   = svc['log_prefix']

        if not entry_script.exists():
            log.warning(f'  [WARN] 入口脚本不存在: {entry_script}, 跳过 {service_name}')
            results[key] = {'success': False, 'message': f'Entry script not found: {entry_script}'}
            continue

        log.info(f'\n  -> 安装服务: {service_name}')

        # 先停止并移除已有的同名服务（幂等）
        subprocess.run([nssm_exe, 'stop', service_name], capture_output=True)
        subprocess.run([nssm_exe, 'remove', service_name, 'confirm'], capture_output=True)

        # 安装服务
        result = subprocess.run(
            [nssm_exe, 'install', service_name, python_exe, str(entry_script)],
            capture_output=True, text=True, encoding='utf-8', errors='replace'
        )
        if result.returncode != 0:
            msg = result.stderr.strip() or result.stdout.strip()
            log.error(f'  [FAIL] 安装 {service_name} 失败: {msg}')
            results[key] = {'success': False, 'message': msg}
            continue

        # 设置环境变量：开发模式 vs 生产模式；并把日志目录钉到数据根
        # （liblog 默认写 %LOCALAPPDATA%，服务却常以 LocalSystem 运行 → 日志会落进
        #  服务账户的用户目录，人根本找不到）
        mode_env = 'DBOX_DEV_MODE=1' if dev_mode else 'DBOX_SERVICE_MODE=1'
        env_list = [mode_env, f'DBOX_LOG_DIR={log_dir}']

        # 配置服务参数
        nssm_sets = [
            ('AppDirectory',  str(source_dir)),
            ('DisplayName',   svc['display_name']),
            ('Description',   svc['description']),
            ('Start',         'SERVICE_AUTO_START'),
            ('AppStdout',     str(log_dir / f'{log_prefix}_stdout.log')),
            ('AppStderr',     str(log_dir / f'{log_prefix}_stderr.log')),
            ('AppRestartDelay', '5000'),
            # 每个 KEY=VAL 必须是独立的 argv：NSSM 会把带空格的一整串当成一条环境变量
            # （name=A、value="1 B=2"），服务因此起不来。
            ('AppEnvironmentExtra', env_list),
        ]

        for param, value in nssm_sets:
            args = [nssm_exe, 'set', service_name, param] + (
                list(value) if isinstance(value, list) else [str(value)])
            r = subprocess.run(
                args, capture_output=True, text=True, encoding='utf-8', errors='replace'
            )
            if r.returncode != 0:
                log.warning(f'    set {param} failed: {r.stderr.strip()}')

        log.info(f'  [OK]  {service_name} 已注册')
        log.info(f'        工作目录: {source_dir}')
        log.info(f'        入口脚本: {entry_script}')
        log.info(f'        环境变量: {", ".join(env_list)}')

        results[key] = {'success': True, 'service_name': service_name}

    return results


def uninstall_services(nssm_exe: str, services: list[str] | None = None):
    """卸载服务"""
    log.info('\n[卸载服务]')
    
    keys_to_uninstall = services or list(NSSM_SERVICES.keys())
    
    for key in keys_to_uninstall:
        svc = NSSM_SERVICES.get(key)
        if not svc:
            continue
        
        service_name = svc['service_name']
        log.info(f'  -> 停止并移除: {service_name}')
        
        subprocess.run([nssm_exe, 'stop', service_name], capture_output=True)
        result = subprocess.run([nssm_exe, 'remove', service_name, 'confirm'], capture_output=True)
        
        if result.returncode == 0:
            log.info(f'  [OK]  {service_name} 已卸载')
        else:
            log.info(f'  [SKIP] {service_name} 不存在或已卸载')


# ============================================================
# 入口
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description='Dbox 服务安装脚本（源码直接运行，支持热加载）',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python scripts/install.py --dev          # 开发模式：启用热加载
  python scripts/install.py --prod         # 生产模式：不启用热加载
  python scripts/install.py --update       # 更新服务配置
  python scripts/install.py --uninstall    # 卸载服务
  python scripts/install.py --services web --dev  # 只安装 web 服务（开发模式）
        """
    )
    parser.add_argument(
        '--dev', action='store_true',
        help='开发模式：启用热加载，设置 DBOX_DEV_MODE=1'
    )
    parser.add_argument(
        '--prod', action='store_true',
        help='生产模式：不启用热加载，设置 DBOX_SERVICE_MODE=1'
    )
    parser.add_argument(
        '--update', action='store_true',
        help='更新模式：重新注册服务（默认使用开发模式）'
    )
    parser.add_argument(
        '--uninstall', action='store_true',
        help='卸载所有服务'
    )
    parser.add_argument(
        '--services', nargs='+', choices=list(NSSM_SERVICES.keys()),
        help='只安装指定服务（默认: 全部）'
    )
    parser.add_argument(
        '--start', action='store_true',
        help='安装完成后自动启动服务'
    )
    args = parser.parse_args()

    # 确定模式
    if args.dev and args.prod:
        log.error('错误: --dev 和 --prod 不能同时使用')
        sys.exit(1)
    
    dev_mode = args.dev or (args.update and not args.prod)
    
    print('=' * 60)
    print('  Dbox Installer (Source Mode)')
    print('=' * 60)
    print(f'  源码目录: {SOURCE_DIR}')
    print(f'  模式    : {"开发模式（热加载）" if dev_mode else "生产模式"}')
    print('=' * 60)

    # 查找 NSSM
    nssm_exe = find_nssm()
    if nssm_exe is None:
        log.error('\n[ERROR] nssm.exe 未找到，无法注册服务')
        log.error('  下载 NSSM: https://nssm.cc/download')
        log.error('  或手动安装: nssm install dbox-web ...')
        sys.exit(1)

    # 卸载模式
    if args.uninstall:
        uninstall_services(nssm_exe, args.services)
        print('\n' + '=' * 60)
        print('  [OK] 卸载完成')
        print('=' * 60)
        return

    # 记录安装信息（后台「版本信息」卡片的 安装时间 / 来源目录 / 升级状态 数据源）
    install_info = record_install_info(SOURCE_DIR)
    log.info(f'  首次安装: {install_info.get("install_time")}')
    if install_info.get('is_update'):
        log.info(f'  已升级: {install_info.get("previous_version")} → {install_info.get("version")}')

    # 注册服务
    reg_results = register_nssm_services(
        SOURCE_DIR, nssm_exe,
        dev_mode=dev_mode,
        services=args.services
    )

    # 自动启动
    if args.start:
        log.info('\n[自动启动服务]')
        for key, res in reg_results.items():
            if res.get('success'):
                svc_name = res['service_name']
                r = subprocess.run(
                    [nssm_exe, 'start', svc_name],
                    capture_output=True, text=True, encoding='utf-8', errors='replace'
                )
                if r.returncode == 0:
                    log.info(f'  [OK]  {svc_name} 已启动')
                else:
                    log.warning(f'  [WARN] {svc_name} 启动失败: {r.stderr.strip()}')

    print('\n' + '=' * 60)
    print('  [OK] 安装完成')
    print('=' * 60)
    print('\n使用方式:')
    if dev_mode:
        print('  开发模式（热加载）:')
        print('    - 修改代码后自动重载，无需重启服务')
        print('    - 前端: http://localhost:5173 (Vue 热更新)')
        print('    - 后端: http://localhost:8080 (Flask 热更新)')
    else:
        print('  生产模式:')
        print('    - 代码修改后需要重启服务才能生效')
    print('\n常用命令:')
    print('  启动服务: nssm start dbox-web')
    print('  停止服务: nssm stop dbox-web')
    print('  重启服务: nssm restart dbox-web')
    print('  查看状态: nssm status dbox-web')
    print('  卸载服务: python scripts/install.py --uninstall')


if __name__ == '__main__':
    main()
