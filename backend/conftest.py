"""pytest 共享配置：把 backend/ 根目录加入 sys.path，使 `import app.*` 可用。"""
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
