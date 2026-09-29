# -*- coding: utf-8 -*-
"""
一次性迁移脚本：将历史 operation.log 中的中文结构化字段改写为英文，
以匹配新版 audit.py 的日志格式（全英文，文件名等外部内容除外）。

仅做确定性的 token 映射，不改写日志内容中的文件名/路径/异常等外部文本。
迁移前会先备份原文件为 operation.log.bak.<timestamp>。
"""
import os
import re
import shutil
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
from shared.data_paths import logs_dir

# 日志在平台数据区（DBOX_LOG_DIR / DBOX_DATA_DIR 可覆盖），不是仓库里的 data/logs。
# 原先写的是相对路径 os.path.join('data', 'logs')：从仓库根运行时它去源码树里找文件，
# 而 `.gitignore` 的 `data/`、`logs/` 两条规则把这个错误假设一起藏住了。
LOG_DIR = logs_dir()
SRC = os.path.join(LOG_DIR, 'operation.log')

# 动作名映射
ACTION_MAP = {
    '用户登录': 'user login',
    '用户注册': 'user register',
    '用户登出': 'user logout',
    'API调用': 'API call',
    '保存设置': 'save settings',
    '创建用户': 'create user',
    '更新用户': 'update user',
    '删除用户': 'delete user',
    '修改密码': 'change password',
    '批量删除视频': 'batch delete videos',
    '永久删除回收站资源': 'permanently delete recycle-bin item',
    '清空回收站': 'empty recycle bin',
    '上传视频': 'upload video',
    '扫描新增视频': 'scan new videos',
    '创建资源库': 'create library',
    '删除资源库': 'delete library',
    '添加资源库权限': 'add library permission',
    '更新资源库权限': 'update library permission',
    '删除资源库权限': 'delete library permission',
}

# 角色映射
ROLE_MAP = {
    '超级管理员': 'super_admin',
    '管理员': 'admin',
    '普通用户': 'user',
    '访客': 'guest',
}


def translate(line: str) -> str:
    # 动作=xxx -> action=xxx
    def action_repl(m):
        key = m.group(1).strip()
        return 'action=' + ACTION_MAP.get(key, key)
    line = re.sub(r'动作=([^|]+)', action_repl, line)

    # 用户= -> user=
    line = line.replace('用户=', 'user=')

    # 结果=成功/失败 -> result=success/failed
    line = line.replace('结果=成功', 'result=success')
    line = line.replace('结果=失败', 'result=failed')

    # 目标= -> target=
    line = line.replace('目标=', 'target=')

    # 角色=xxx -> role=xxx
    def role_repl(m):
        key = m.group(1).strip()
        return 'role=' + ROLE_MAP.get(key, key)
    line = re.sub(r'角色=([^|)]+)', role_repl, line)

    return line


def main():
    if not os.path.exists(SRC):
        print('operation.log 不存在，跳过')
        return
    bak = SRC + '.bak.' + datetime.now().strftime('%Y%m%d%H%M%S')
    shutil.copy2(SRC, bak)
    print(f'已备份: {bak}')

    with open(SRC, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    out = []
    changed = 0
    for ln in lines:
        new = translate(ln)
        if new != ln:
            changed += 1
        out.append(new)

    with open(SRC, 'w', encoding='utf-8') as f:
        f.writelines(out)

    print(f'迁移完成：共 {len(lines)} 行，改写 {changed} 行')


if __name__ == '__main__':
    main()
