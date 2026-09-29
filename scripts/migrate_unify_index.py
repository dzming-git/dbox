# -*- coding: utf-8 -*-
"""
统一双索引源迁移脚本（2026-07-12）

背景：
  resourced 曾独立扫描视频并写入 resource.db 的 resource_items 表（全文件 sha256），
  而 web 使用独立的 Video 表（文件内容指纹）作为唯一被用户消费的索引。
  两者 hash 算法不同、永不交汇，resource_items 成为「死数据」且造成双索引不一致。

  本次改造已将索引权威源统一为 web 的 Video 表（com.dplayer.web），
  resourced 退化为「库/文件夹路径注册表」，不再写 resource_items。

本脚本职责（数据迁移 / 清理）：
  1. 备份 data/databases/resource.db
  2. 删除已废弃的 resource_items 表（及索引），回收空间
  3. 校验 web 索引完整性：dplayer.db 的 videos 数量、各视频库文件夹注册是否完整
  4. 输出迁移前后对比

用法：
  python scripts/migrate_unify_index.py
建议：迁移前停止 resourced 服务（可选，避免并发写锁），迁移后重启 resourced / web。
"""
import os
import sys
import shutil
import sqlite3
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESOURCE_DB = os.path.join(BASE_DIR, 'data', 'databases', 'resource.db')
DPLAYER_DB = os.path.join(BASE_DIR, 'data', 'databases', 'dplayer.db')


def backup_db(path):
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    bak = path + '.bak_unify_' + ts
    shutil.copy2(path, bak)
    print(f'  已备份: {bak}')
    return bak


def count_rows(conn, table, where=''):
    cur = conn.cursor()
    cur.execute(f"SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
    if not cur.fetchone():
        return None
    cur.execute(f"SELECT COUNT(*) FROM {table} {where}")
    return cur.fetchone()[0]


def main():
    print('=' * 64)
    print('  统一双索引源迁移：清理 resourced 的 resource_items 死表')
    print('=' * 64)
    print(f'  resource.db : {RESOURCE_DB}')
    print(f'  dplayer.db  : {DPLAYER_DB}')
    print()

    if not os.path.exists(RESOURCE_DB):
        print('[跳过] resource.db 不存在，无需迁移。')
        return

    # 1. 备份
    print('[1/4] 备份 resource.db ...')
    backup_db(RESOURCE_DB)

    # 2. 迁移前统计 + 删除死表
    rconn = sqlite3.connect(RESOURCE_DB)
    rconn.row_factory = sqlite3.Row
    before_items = count_rows(rconn, 'resource_items')
    before_libs = count_rows(rconn, 'resource_libraries')
    before_folders = count_rows(rconn, 'resource_folders')
    print(f'[2/4] 迁移前：resource_items={before_items}（待清理），'
          f'resource_libraries={before_libs}，resource_folders={before_folders}')

    if before_items is not None:
        print('  删除 resource_items 表（含索引）...')
        rconn.execute('DROP TABLE IF EXISTS resource_items')
        rconn.execute('DROP INDEX IF EXISTS idx_resource_items_hash')
        rconn.execute('DROP INDEX IF EXISTS idx_resource_items_library')
        rconn.execute('DROP INDEX IF EXISTS idx_resource_items_folder')
        rconn.commit()
        print('  已删除 resource_items。')
    else:
        print('  resource_items 表不存在，无需清理。')

    # 回收空间
    print('  VACUUM 回收空间...')
    rconn.execute('VACUUM')
    rconn.commit()

    after_items = count_rows(rconn, 'resource_items')
    after_libs = count_rows(rconn, 'resource_libraries')
    after_folders = count_rows(rconn, 'resource_folders')
    rconn.close()

    # 3. 校验 web 索引完整性
    print('[3/4] 校验 web 索引（Video 表）完整性...')
    if os.path.exists(DPLAYER_DB):
        dconn = sqlite3.connect(DPLAYER_DB)
        dconn.row_factory = sqlite3.Row
        video_count = count_rows(dconn, 'videos')
        lib_count = count_rows(dconn, 'video_libraries')
        # 各库的 Video 分布
        dcur = dconn.cursor()
        dcur.execute('SELECT library_id, COUNT(*) AS cnt FROM videos GROUP BY library_id')
        per_lib = {row['library_id']: row['cnt'] for row in dcur.fetchall()}
        dconn.close()
        print(f'  videos 总数={video_count}，video_libraries={lib_count}')
        for lid, cnt in sorted(per_lib.items(), key=lambda x: (x[0] is None, x[0])):
            print(f'    library_id={lid}: {cnt} 个视频')
    else:
        print('  [警告] dplayer.db 不存在，无法校验 web 索引。')

    # 4. 汇总
    print('[4/4] 迁移完成。对比：')
    print(f'  resource_items : {before_items} -> {after_items}（已清理）')
    print(f'  resource_libraries : {before_libs} -> {after_libs}（保留，路径注册表）')
    print(f'  resource_folders   : {before_folders} -> {after_folders}（保留，路径注册表）')
    print()
    print('  索引权威源现已统一为 web 的 Video 表（com.dplayer.web）。')
    print('  请重启 resourced 与 web 服务使新代码生效。')
    print('=' * 64)


if __name__ == '__main__':
    main()
