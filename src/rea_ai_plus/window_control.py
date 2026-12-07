"""Always-on-Top (floating DAW plugin window mode) controller for Rea Ai Plus on Windows."""

from __future__ import annotations

import os
from typing import Any


class WindowPinController:
    """Controls Win32 HWND_TOPMOST / HWND_NOTOPMOST for the Rea Ai Plus desktop window."""

    def __init__(self, title_hint: str = "Rea Ai Plus") -> None:
        self.title_hint = title_hint.lower()
        self.pinned: bool = False

    def set_pinned(self, pinned: bool) -> dict[str, Any]:
        self.pinned = bool(pinned)
        matched_hwnds: list[int] = []

        if os.name == "nt":
            try:
                import win32con  # type: ignore[import-untyped]
                import win32gui  # type: ignore[import-untyped]

                def _enum_cb(hwnd: int, acc: list[int]) -> None:
                    if win32gui.IsWindowVisible(hwnd):
                        title = (win32gui.GetWindowText(hwnd) or "").lower()
                        if self.title_hint in title:
                            acc.append(hwnd)

                win32gui.EnumWindows(_enum_cb, matched_hwnds)
                insert_after = win32con.HWND_TOPMOST if self.pinned else win32con.HWND_NOTOPMOST
                flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
                for hwnd in matched_hwnds:
                    win32gui.SetWindowPos(hwnd, insert_after, 0, 0, 0, 0, flags)
            except Exception as exc:
                return {
                    "ok": True,
                    "pinned": self.pinned,
                    "applied_windows": 0,
                    "note": str(exc),
                }

        return {
            "ok": True,
            "pinned": self.pinned,
            "applied_windows": len(matched_hwnds),
        }
