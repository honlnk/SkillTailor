"""上传包内容筛查（P08-03）：凭据阻断、疑似业务数据人工标记。

口径（架构文档"示例必须使用公开样例或合成数据，上传校验对疑似凭据和
业务数据给出阻断或人工处理结果"）：
- 凭据类（私密钥块、云厂商 Key、常见 LLM/平台令牌、带长字面值的
  密码类赋值、Bearer/JWT）→ 上传直接阻断（ScreeningRejected），
  不产生版本行；反馈只含路径、类型与掩码摘录，绝不回显完整密文；
- 疑似业务数据/PII（手机号、身份证号、长数字卡号、非合成域邮箱）→
  不阻断，记入版本 scan_flags 交管理员人工复核（P08-06 展示），
  合成域（example.com 等）不标记；
- 扫描作用于上传包内全部文本文件（说明/配置/示例/引用同权），模型
  Key 藏在 workflow.json 参数里同样被阻断；
- 上传包本身只含允许文件（来源个人修订的文件副本，P08-02），会话、
  执行日志与模型 Key 无进入通道（结构保证，测试固化）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.infrastructure.errors import ValidationAppError

# ---------------------------------------------------------------- 凭据（阻断）

# (类型, 正则)；正则均要求实际凭据形态，说明文字提到字段名不匹配
CREDENTIAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("私钥块", re.compile(
        r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
    ("云访问密钥", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("云秘密密钥", re.compile(
        r"(?i)\baws_secret_access_key\b\s*[:=]\s*[^\s]{16,}")),
    ("模型服务 Key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("代码托管令牌", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("团队令牌", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("密码类赋值", re.compile(
        r"(?i)\b(?:password|passwd|secret|api_key|apikey|access_token|"
        r"client_secret)\b\s*[:=]\s*[\"']?[^\s\"']{12,}")),
    ("Bearer 凭据", re.compile(
        r"(?i)\bAuthorization\b\s*[:=]?\s*Bearer\s+[A-Za-z0-9._~+/-]{16,}")),
    ("JWT", re.compile(
        r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b")),
    ("带凭据的连接串", re.compile(
        r"(?i)\b(?:mysql|postgres(?:ql)?|redis|mongodb)(?:\+[a-z]+)?://"
        r"[^\s/:@]+:[^\s/:@]+@")),
)


class ScreeningRejected(ValidationAppError):
    """上传包含疑似凭据被阻断（422）；message/detail 只含掩码信息。"""


@dataclass(frozen=True)
class Finding:
    """一处扫描发现：路径 + 类型 + 掩码摘录（不回显完整敏感文本）。"""
    path: str
    kind: str
    excerpt: str


def mask(text: str) -> str:
    """摘录掩码：保留首尾少量字符，中间以 … 代替。"""
    text = text.strip()
    if len(text) <= 8:
        return text[:2] + "…"
    return f"{text[:4]}…{text[-2:]}"


def scan_credentials(files: dict[str, str]) -> list[Finding]:
    """全文件扫描凭据形态；命中即返回（调用方阻断上传）。"""
    findings: list[Finding] = []
    for path in sorted(files):
        content = files[path]
        for kind, pattern in CREDENTIAL_PATTERNS:
            for match in pattern.finditer(content):
                findings.append(Finding(
                    path=path, kind=kind, excerpt=mask(match.group(0))))
    return findings


# ------------------------------------------------------- 疑似业务数据（标记）

SYNTHETIC_EMAIL_DOMAINS = frozenset({
    "example.com", "example.org", "example.net",
    "test.com", "test.local", "localhost", "synthetic.local",
})

FLAG_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("手机号", re.compile(r"\b1[3-9]\d{9}\b")),
    ("身份证号形态", re.compile(r"\b\d{17}[\dXx]\b")),
    ("长数字卡号形态", re.compile(r"\b\d{16,19}\b")),
)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def scan_business_data(files: dict[str, str]) -> list[Finding]:
    """疑似业务数据/PII 扫描；结果随版本落库供管理员复核（不阻断）。"""
    findings: list[Finding] = []
    for path in sorted(files):
        content = files[path]
        for kind, pattern in FLAG_PATTERNS:
            for match in pattern.finditer(content):
                findings.append(Finding(
                    path=path, kind=kind, excerpt=mask(match.group(0))))
        for match in _EMAIL.finditer(content):
            domain = match.group(1).lower()
            if domain not in SYNTHETIC_EMAIL_DOMAINS:
                findings.append(Finding(
                    path=path, kind="非合成域邮箱",
                    excerpt=mask(match.group(0))))
    return findings


def findings_payload(findings: list[Finding]) -> list[dict]:
    return [{"path": f.path, "kind": f.kind, "excerpt": f.excerpt}
            for f in findings]


def screen_upload_files(files: dict[str, str]) -> list[Finding]:
    """上传前筛查入口：疑似凭据直接阻断（异常消息只含掩码摘录）。

    返回疑似业务数据标记（可为空），由调用方随版本落库。
    """
    credentials = scan_credentials(files)
    if credentials:
        detail = "; ".join(
            f"{f.path}：{f.kind}（{f.excerpt}）" for f in credentials[:5])
        raise ScreeningRejected(
            f"上传包包含疑似凭据，已阻断（{len(credentials)} 处）：{detail}")
    return scan_business_data(files)
