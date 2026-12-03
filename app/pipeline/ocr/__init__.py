import os
import sys
import time
import traceback
from app.pipeline.ocr.base import OCRBackend, OcrResult
from app.pipeline.ocr.tesseract_backend import TesseractBackend
from app.pipeline.ocr.paddle_backend import PaddleBackend

# Why the last get_backend() fell back to Tesseract despite OCR_BACKEND=vlm, or
# None if it did not fall back. Surfaced via get_vlm_fallback_reason() /
# backend_status() and folded into the auto-balloon error so a VRAM-contention
# failure reads as an actionable message instead of a bare capability error.
_fallback_reason = None


def _log(msg: str) -> None:
    print(f"[sindri.ocr] {msg}", file=sys.stderr, flush=True)


def get_vlm_fallback_reason():
    """Reason the VLM backend was unavailable on the last get_backend(), or None."""
    return _fallback_reason


def _vlm_factory() -> OCRBackend:
    """Construct the VLM backend. Isolated so the load can be retried and so
    tests can substitute a failing factory without importing torch."""
    from app.pipeline.ocr.vlm_backend import VLMBackend
    return VLMBackend()


def _vllm_factory() -> OCRBackend:
    """Construct the vLLM backend (route B: the same base and adapter, served by
    vLLM instead of transformers). Isolated for the same two reasons as
    _vlm_factory, and for a third: vllm is not installed outside the GPU image,
    so the import must not happen until something actually asks for it."""
    from app.pipeline.ocr.vllm_backend import VLLMBackend
    return VLLMBackend()


def _hybrid_factory() -> OCRBackend:
    """Construct the hybrid backend (the 32B localises, the 72B transcribes).

    Isolated for the same reasons as the two above, and for one of its own: it
    builds TWO checkpoints, so a failure here can mean either card. The reason
    string names `hybrid` rather than "the VLM" precisely so the reader is not
    sent to the single-model path that did not fail."""
    from app.pipeline.ocr.hybrid_backend import HybridBackend
    return HybridBackend()


def _paddle_factory() -> OCRBackend:
    """Build the PaddleOCR backend eagerly, so a missing package or a failed
    model download surfaces at selection (and falls back loudly) rather than as
    an empty read on the reviewer's first scan."""
    backend = PaddleBackend()
    from app.pipeline.ocr.paddle_backend import _build_engine
    backend._engine = _build_engine()
    return backend


# The GPU backends, by the OCR_BACKEND value that selects each. Names are
# matched EXACTLY: `vlm` and `vllm` differ by one character and mean different
# serving stacks, which runner._serving_backend() records separately, so a loose
# match would run one route under the other's run name and the dumps would be
# indistinguishable. Values are attribute names rather than the functions
# themselves so that a test substituting a failing factory on this module is
# still what get_backend() calls.
_GPU_BACKENDS = {"vlm": "_vlm_factory", "vllm": "_vllm_factory",
                 "hybrid": "_hybrid_factory"}


def _load_vlm_with_retry(factory, attempts: int = None, delay: float = None,
                         sleep=None):
    """Call `factory` up to `attempts` times, sleeping `delay` seconds between
    tries, and return the first success. VLM load failures on this HPC host are
    usually transient GPU-VRAM contention (another job holding the card), so a
    short retry often recovers. Re-raises the last error if all attempts fail.
    attempts/delay default from VLM_LOAD_RETRIES / VLM_LOAD_RETRY_DELAY."""
    if attempts is None:
        try:
            attempts = int(os.getenv("VLM_LOAD_RETRIES", "3"))
        except ValueError:
            attempts = 3
    if delay is None:
        try:
            delay = float(os.getenv("VLM_LOAD_RETRY_DELAY", "8"))
        except ValueError:
            delay = 8.0
    if sleep is None:
        sleep = time.sleep      # resolved at call time so it stays monkeypatchable
    attempts = max(1, attempts)
    last = None
    for i in range(attempts):
        try:
            return factory()
        except Exception as e:
            last = e
            _log(f"VLM load attempt {i + 1}/{attempts} failed: {e!r}")
            if i < attempts - 1:
                sleep(delay)
    raise last


def _gpu_available() -> bool:
    try:
        import torch
        avail = torch.cuda.is_available()
        _log(f"torch.cuda.is_available() = {avail}")
        return avail
    except Exception as e:
        _log(f"torch unavailable: {e!r}")
        return False


def get_backend() -> OCRBackend:
    """Select the OCR backend from OCR_BACKEND. Falls back to Tesseract, but
    never *silently*: any fallback records `_fallback_reason` (logged, exposed on
    the health endpoint, and folded into the auto-balloon error) and the VLM load
    is retried first to ride out transient GPU-VRAM contention."""
    global _fallback_reason
    _fallback_reason = None
    choice = os.getenv("OCR_BACKEND", "tesseract").lower()
    if choice == "paddle":
        # A CPU experiment, so no GPU check and no retry (nothing contended to
        # ride out); a failed import or model download still falls back loudly.
        try:
            backend = _paddle_factory()
            _log("active backend: paddle")
            return backend
        except Exception as e:
            traceback.print_exc()
            _fallback_reason = (f"OCR_BACKEND=paddle requested but it failed to "
                                f"load ({e!r}) — is paddleocr installed "
                                "(requirements-paddle.txt)?")
            _log(_fallback_reason + "; falling back to Tesseract")
            return TesseractBackend()
    if choice not in _GPU_BACKENDS:
        _log("active backend: Tesseract")
        return TesseractBackend()

    if not _gpu_available():
        _fallback_reason = (f"OCR_BACKEND={choice} requested but no CUDA GPU "
                            "was detected")
        _log(_fallback_reason + "; falling back to Tesseract")
        return TesseractBackend()

    try:
        backend = _load_vlm_with_retry(globals()[_GPU_BACKENDS[choice]])
        _log(f"active backend: {choice}")
        return backend
    except Exception as e:
        traceback.print_exc()
        # The reason names the backend that was ASKED for, not "the VLM": it
        # reaches the auto-balloon error and the health endpoint, and on a host
        # where both serving stacks are plausible a wrong name sends the reader
        # to the wrong code.
        _fallback_reason = (
            f"OCR_BACKEND={choice} requested but that backend failed to load "
            f"({e!r}) — the GPU is likely out of memory (another job holding "
            "the card). Free the GPU or lower VLM_MODEL_ID, then retry.")
        _log(_fallback_reason + "; falling back to Tesseract")
        return TesseractBackend()


def backend_status() -> dict:
    """Lightweight introspection for a health endpoint (no model load)."""
    try:
        import torch
        cuda = bool(torch.cuda.is_available())
    except Exception:
        cuda = False
    return {"ocr_backend_requested": os.getenv("OCR_BACKEND", "tesseract"),
            "cuda": cuda, "vlm_fallback_reason": _fallback_reason}


__all__ = ["OCRBackend", "OcrResult", "get_backend", "backend_status",
           "get_vlm_fallback_reason", "TesseractBackend", "PaddleBackend"]
