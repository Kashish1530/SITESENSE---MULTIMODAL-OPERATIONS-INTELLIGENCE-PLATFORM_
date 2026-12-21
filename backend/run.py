import os

# Bound OpenMP/MKL/BLAS thread arenas so CPU inference (PyTorch + PaddleOCR) stays memory-safe on 8GB hosts
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
# Suppress noisy model weight/progress bars and force clear highlighted terminal logs
os.environ.setdefault("TQDM_DISABLE", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("PYTHONUNBUFFERED", "1")
os.environ.setdefault("SITESENSE_COLOR_LOGS", "1")

import uvicorn
from app.config.settings import get_settings
from app.core.logging import highlight_links

if __name__ == "__main__":
    settings = get_settings()
    base = f"http://localhost:{settings.PORT}"
    print("\x1b[1;36m" + "=" * 68 + "\x1b[0m")
    print(f"  \x1b[1;97m{settings.PROJECT_NAME}\x1b[0m")
    print("\x1b[1;36m" + "=" * 68 + "\x1b[0m")
    print(f"  * Backend API : {highlight_links(base, use_color=True)}")
    print(f"  * Swagger Docs: {highlight_links(base + '/docs', use_color=True)}")
    print(f"  * Health Check: {highlight_links(base + '/api/v1/health', use_color=True)}")
    print("\x1b[1;36m" + "=" * 68 + "\x1b[0m")
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
        reload_dirs=["app"] if settings.DEBUG else None,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1,::1",
        access_log=False,
        log_level="warning",
    )
