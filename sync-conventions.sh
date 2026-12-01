#!/usr/bin/env bash
# sync-conventions.sh — 把 coding-conventions 的默认个人偏好写入个人父级 AGENTS.md
#
# 用法：
#   ./sync-conventions.sh
#
# 只更新 ~/Documents/projects/AGENTS.md 中已声明的受控块：
#   <!-- coding-conventions:begin preferences -->
#   ...
#   <!-- coding-conventions:end preferences -->
#
# 块内容取自 skills/coding-conventions/preferences/ 的 general.md、java.md、review.md。
# 团队约定正文归 example-org/dev/code-conventions；项目用该仓 tools/agents_md.py 写链接块，本脚本不处理。

set -euo pipefail

TARGET="$HOME/Documents/projects/AGENTS.md"
PREFERENCES_ROOT="$(cd "$(dirname "$(realpath "$0")")" && pwd)/skills/coding-conventions/preferences"

echo "==> sync-conventions"

if [ ! -f "$TARGET" ]; then
  echo "  skip: $TARGET 不存在"
  exit 0
fi

python3 - "$TARGET" "$PREFERENCES_ROOT" <<'PYEOF'
import os
import re
import sys

target, preferences_root = sys.argv[1], sys.argv[2]
FILES = ('general.md', 'java.md', 'review.md')
BEGIN = '<!-- coding-conventions:begin preferences -->'
END = '<!-- coding-conventions:end preferences -->'

content = open(target, encoding='utf-8').read()
if BEGIN not in content:
    print(f'  skip: {target} 没有 preferences 受控块')
    sys.exit(0)

body = '\n\n'.join(
    open(os.path.join(preferences_root, name), encoding='utf-8').read().strip()
    for name in FILES
)
block = f'{BEGIN}\n{body}\n{END}\n'
updated = re.sub(re.escape(BEGIN) + r'.*?' + re.escape(END) + r'\n?', lambda _: block, content, count=1, flags=re.S)
if updated == content:
    print(f'  unchanged [preferences]: {target}')
else:
    open(target, 'w', encoding='utf-8').write(updated)
    print(f'  updated [preferences]: {target}')
PYEOF

echo "==> done"
