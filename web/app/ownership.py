"""Ownership semantics shared by the control page and the merged status page.

Both pages must agree on what "running" means: a model is running only when
its process has an identified owner *and* its service port is listening.
A process that is still loading weights (H3 takes several minutes) is
"starting", not running.
"""

from __future__ import annotations

from .manager import Detection, ModelState


def ownership_state(detection: Detection, state: ModelState) -> tuple[str, str]:
    """Return the (label, tone) pair for a model, from live detection."""

    if detection.managed:
        if detection.unit_name:
            return (
                ("运行中（systemd 单元）" if detection.port_open else "启动中（systemd 单元）"),
                "success" if detection.port_open else "warning",
            )
        return (
            ("运行中（本系统）" if detection.port_open else "启动中（本系统）"),
            "success" if detection.port_open else "warning",
        )
    if detection.unmanaged and detection.marker_match:
        return (
            ("运行中（外部进程）" if detection.port_open else "启动中（外部进程）"),
            "warning",
        )
    if detection.unmanaged:
        return ("端口冲突", "danger")
    if state.last_status == "failed":
        return ("已停止（上次启动失败）", "danger")
    return ("已停止", "neutral")
