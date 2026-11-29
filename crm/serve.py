"""Запуск мини-CRM отдельным процессом.

    python3 crm/serve.py                # 127.0.0.1:8097
    CRM_PORT=8110 python3 crm/serve.py  # другой порт

Порт 8097 выбран потому, что 8093–8096 и 8099 заняты платформой и её превью.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import uvicorn  # noqa: E402

import db  # noqa: E402

if __name__ == "__main__":
    db.init()
    host = os.environ.get("CRM_HOST", "127.0.0.1")
    port = int(os.environ.get("CRM_PORT", "8097"))
    print(f"мини-CRM: http://{host}:{port}/crm/  база: {db.DB_PATH}", flush=True)
    uvicorn.run("api:app", host=host, port=port, app_dir=os.path.dirname(os.path.abspath(__file__)))
