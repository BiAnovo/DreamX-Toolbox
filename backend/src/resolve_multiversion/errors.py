from __future__ import annotations

from dataclasses import dataclass

from .models import BatchFailure


@dataclass(frozen=True)
class FailureDefinition:
    code: str
    title: str
    problem: str
    solution: str
    retryable: bool = True

    def build(self, detail: str) -> BatchFailure:
        return BatchFailure(
            code=self.code,
            title=self.title,
            problem=self.problem,
            solution=self.solution,
            retryable=self.retryable,
            technical_detail=detail,
        )


ERROR_CATALOG: tuple[FailureDefinition, ...] = (
    FailureDefinition(
        "RVM-SOURCE-STATE-001",
        "源时间线状态在预检后发生变化",
        "执行时读取到的源时间线轨道启用状态与预检快照不一致，自动化已停止以避免输出错误版本。",
        "不要在预检后手动切换或修改源时间线；先点击“刷新状态”并重新预检。若连续出现，请重启 Resolve 和本软件后再试。",
    ),
    FailureDefinition(
        "RVM-PROJECT-CONTEXT-001",
        "当前 Resolve 工程发生变化",
        "批次开始后当前工程或工程身份与预检时不同，任务未执行。",
        "切回预检时使用的 Resolve 工程，刷新状态、重新预检后再创建批次。",
    ),
    FailureDefinition(
        "RVM-TIMELINE-ACTIVATION-001",
        "源时间线切换确认失败",
        "自动化切换源时间线后，Resolve 没有返回请求的稳定时间线 ID。",
        "保持 Resolve 前台并关闭可能占用时间线的操作，刷新状态后重试；若持续出现，重启 Resolve。",
    ),
    FailureDefinition(
        "RVM-TIMELINE-PROVISION-001",
        "任务时间线创建失败",
        "无法复制、命名或验证任务专用时间线，渲染尚未开始。",
        "检查 Resolve 工程是否可编辑，并清理工程内残留的 __RVM_ 临时时间线后重新预检。",
    ),
    FailureDefinition(
        "RVM-TRACK-MASK-001",
        "任务时间线轨道掩码失败",
        "任务专用时间线的音频或字幕轨道启用状态未按版本设置成功。",
        "确认源时间线轨道数量和名称未变化，刷新状态并重新预检后重试。",
    ),
    FailureDefinition(
        "RVM-AUDIO-MAPPING-001",
        "音轨角色映射无效",
        "DIA/BGM 轨道范围不存在、重叠或无法完整覆盖音频轨道。",
        "检查 DIA/BGM 范围、轨道是否存在、是否重叠，然后重新预检。",
    ),
    FailureDefinition(
        "RVM-QUEUE-001",
        "渲染队列操作失败",
        "Resolve 渲染队列未能按批次创建、启动或恢复。",
        "检查 Resolve 是否仍在运行、队列中是否有异常任务，然后刷新状态后重试。",
    ),
    FailureDefinition(
        "RVM-RENDER-001",
        "渲染任务失败",
        "Resolve 返回了失败或取消的渲染结果，可能已有部分文件生成。",
        "检查渲染预设、输出目录权限、磁盘空间和 Resolve 渲染队列；确认已生成文件后再重试。",
    ),
    FailureDefinition(
        "RVM-OUTPUT-001",
        "交付文件校验失败",
        "渲染完成后未找到有效的输出文件或字幕侧车文件。",
        "检查输出目录是否可写、文件是否被占用，并确认对应版本的渲染预设。",
    ),
    FailureDefinition(
        "RVM-RECOVERY-001",
        "Resolve 状态恢复失败",
        "批次结束时未能确认 Resolve 已恢复到批次开始前的工程、时间线或轨道状态。",
        "不要继续操作当前工程；检查并关闭残留 __RVM_ 时间线，确认当前工程状态后再重启软件。",
        retryable=False,
    ),
    FailureDefinition(
        "RVM-BATCH-001",
        "批次内部错误",
        "发生了暂未归类的自动化内部错误。",
        "保留完整日志并导出支持日志；确认 Resolve 状态后再重试。",
    ),
)


def classify_failure(detail: str) -> BatchFailure:
    normalized = detail.lower()
    if "source audio layout changed" in normalized or "source subtitle layout changed" in normalized:
        definition = ERROR_CATALOG[0]
    elif "current project changed" in normalized:
        definition = ERROR_CATALOG[1]
    elif "timeline activation" in normalized or "activate_timeline" in normalized or "source timeline activation" in normalized:
        definition = ERROR_CATALOG[2]
    elif "task timeline creation" in normalized or "prepared task timeline" in normalized or "task timeline identity" in normalized:
        definition = ERROR_CATALOG[3]
    elif "track mask" in normalized or "track enablement" in normalized or "audio mask" in normalized:
        definition = ERROR_CATALOG[4]
    elif "audio role mapping" in normalized or "track range" in normalized:
        definition = ERROR_CATALOG[5]
    elif "restore" in normalized or "recovery" in normalized:
        definition = ERROR_CATALOG[9]
    elif "queue" in normalized or "render queue" in normalized:
        definition = ERROR_CATALOG[6]
    elif "render" in normalized:
        definition = ERROR_CATALOG[7]
    elif "srt" in normalized or "output" in normalized or "artifact" in normalized:
        definition = ERROR_CATALOG[8]
    else:
        definition = ERROR_CATALOG[-1]
    return definition.build(detail)
