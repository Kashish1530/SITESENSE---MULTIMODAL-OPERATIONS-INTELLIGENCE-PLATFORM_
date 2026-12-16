"""Cached PyTorch execution-device resolver with automatic CPU fallback when CUDA kernels are incompatible."""

import logging
from typing import Optional

logger = logging.getLogger("app.core.torch_device")

_RESOLVED_DEVICE: Optional[str] = None


def is_cuda_runtime_error(exc: BaseException) -> bool:
    """Return True if an exception indicates a CUDA kernel/driver/engine failure."""
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "no kernel image",
            "cuda error",
            "cudaerr",
            "unable to find an engine",
            "acceleratorerror",
            "cudnn",
            "cublas",
        )
    )


def resolve_torch_device(*, force_refresh: bool = False) -> str:
    """Probe whether CUDA actually executes Conv2d kernels; fall back to 'cpu' if incompatible."""
    global _RESOLVED_DEVICE
    if _RESOLVED_DEVICE is not None and not force_refresh:
        return _RESOLVED_DEVICE

    try:
        import torch

        if not torch.cuda.is_available():
            _RESOLVED_DEVICE = "cpu"
            return _RESOLVED_DEVICE

        # Probe a tiny Conv2d forward pass — catches sm_XX mismatch (e.g. MX350 sm_61 on cu132 wheel)
        with torch.no_grad():
            conv = torch.nn.Conv2d(1, 1, 1).to("cuda")
            x = torch.zeros((1, 1, 2, 2), device="cuda")
            _ = conv(x)
            torch.cuda.synchronize()
        _RESOLVED_DEVICE = "cuda"
    except Exception as exc:
        logger.warning(
            "CUDA device reported available but kernel execution failed (%s); falling back to CPU.",
            exc,
        )
        _RESOLVED_DEVICE = "cpu"

    return _RESOLVED_DEVICE


def is_cuda_usable() -> bool:
    """Return True only when CUDA is both available and verified to execute kernels."""
    return resolve_torch_device() == "cuda"
