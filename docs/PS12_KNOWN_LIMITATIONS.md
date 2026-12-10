# PS-12 Known Limitations & Architectural Boundaries

1. **Windows Sandbox Socket Loopback Restriction**: `starlette.testclient.TestClient` and Uvicorn server binding use `asyncio`'s `_make_self_pipe()` (`socket.socketpair()`), which is blocked inside restricted sandboxes unless executed directly on the host OS or outside sandbox socket isolation. Offline unit tests (`tests/dashboard/test_dashboard_service_and_integrity.py`, `test_dashboard_observability_and_security.py`) work everywhere, while HTTP integration tests (`test_dashboard_http_integration.py`) carry `@pytest.mark.integration`.
2. **Upstream Data Boundaries Preserved Honestly**:
   - **L1/L2 Microstructure & True VWAP/TWAP**: Marked `UNAVAILABLE` / `UNAVAILABLE_DISABLED`.
   - **PS-06 Trade Journal Episodes**: Remains `0` while `paper_nifty50_default` operates in `SIGNAL_ONLY` mode (`0` fills).
   - **Strategy Viability**: PS-07 (`0` promoted) and PS-11 (`INSUFFICIENT_EVIDENCE`, both Combined Adaptive `-4.84%` and Equal Weight `-5.07%` net-negative) reflect persisted research results honestly.
   - **Pre-2026 Universe Survivorship**: Historical backtests using `CURRENT_UNIVERSE_FALLBACK` display explicit bias disclaimers.
3. **Frontend Recharts Bundle Size**: Vite build warns on chunk size (`628.45 kB` uncompressed / `174.34 kB` gzipped) due to `recharts`; future optimization can code-split chart pages cleanly via `React.lazy`.

