#!/usr/bin/env python3
"""FollowMe v2 云服务快速开通与一键部署 Skills 工程包 - 自动化测试。

覆盖范围:
  * 两个 SKILL.md 结构完整性（frontmatter + 四个必备章节）
  * Terraform / Shell 语法与「无硬编码密钥」检查
  * provision_rds_redis.sh --dry-run 安全演练（不创建任何资源）
  * deploy_followme.sh 的 600 权限强校验与 --dry-run 演练
  * RDS/Redis 适配器 CRUD + 零明文 PII 阻断拦截

设计原则: 不真正创建任何付费云资源，全部通过 dry-run 与本地 Mock 后端完成。
"""
from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# 路径与模块加载
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = PROJECT_ROOT / ".codeartsdoer" / "skills"
INFRA_DIR = PROJECT_ROOT / "infra" / "huaweicloud"

RDS_SKILL = SKILL_ROOT / "huawei-cloud-rds-redis" / "SKILL.md"
DEPLOY_SKILL = SKILL_ROOT / "followme-cloud-deploy" / "SKILL.md"
TF_FILE = INFRA_DIR / "provision_rds_redis.tf"
PROVISION_SH = INFRA_DIR / "provision_rds_redis.sh"
DEPLOY_SH = INFRA_DIR / "deploy_followme.sh"
ADAPTER_PY = INFRA_DIR / "store_rds_redis_adapter.py"

SKILL_FILES = [RDS_SKILL, DEPLOY_SKILL]
SHELL_SCRIPTS = [PROVISION_SH, DEPLOY_SH]


def _load_adapter():
    """通过文件路径加载适配器模块，避免依赖包结构。"""
    spec = importlib.util.spec_from_file_location("store_rds_redis_adapter", ADAPTER_PY)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


adapter = _load_adapter()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. SKILL.md 结构完整性
# ---------------------------------------------------------------------------
def test_skill_files_exist():
    """两个 SKILL.md 均存在且非空。"""
    for path in SKILL_FILES:
        assert path.is_file(), f"缺少 Skill 文件: {path}"
        assert path.stat().st_size > 0, f"Skill 文件为空: {path}"


@pytest.mark.parametrize("skill_path", SKILL_FILES, ids=lambda p: p.parent.name)
def test_skill_frontmatter(skill_path: Path):
    """SKILL.md 必须具备合法 YAML frontmatter（name + description）。"""
    content = _read(skill_path)
    assert content.startswith("---"), "frontmatter 必须以 --- 开头"
    parts = content.split("---", 2)
    assert len(parts) >= 3, "frontmatter 未正确闭合"
    frontmatter = parts[1]
    assert re.search(r"^name:\s*\S+", frontmatter, re.MULTILINE), "缺少 name 字段"
    assert re.search(r"^description:\s*\S+", frontmatter, re.MULTILINE), "缺少 description 字段"
    # name 应为该 Skill 目录名
    name_match = re.search(r"^name:\s*([^\s]+)", frontmatter, re.MULTILINE)
    assert name_match.group(1) == skill_path.parent.name


@pytest.mark.parametrize("skill_path", SKILL_FILES, ids=lambda p: p.parent.name)
def test_skill_required_sections(skill_path: Path):
    """SKILL.md 必须包含触发条件、输入参数、安全约束、执行步骤四大章节。"""
    content = _read(skill_path)
    for keyword in ("触发条件", "输入参数", "安全约束", "执行步骤"):
        assert keyword in content, f"{skill_path.name} 缺少章节: {keyword}"


# ---------------------------------------------------------------------------
# 2. Terraform 检查
# ---------------------------------------------------------------------------
def test_terraform_resources_present():
    """Terraform 模板应声明 VPC / 安全组 / RDS / DCS 资源与敏感变量。"""
    content = _read(TF_FILE)
    expected = [
        'resource "huaweicloud_vpc"',
        'resource "huaweicloud_vpc_subnet"',
        'resource "huaweicloud_networking_secgroup"',
        'resource "huaweicloud_networking_secgroup_rule"',
        'resource "huaweicloud_rds_instance"',
        'resource "huaweicloud_dcs_instance"',
        'provider "huaweicloud"',
        "sensitive   = true",
    ]
    for item in expected:
        assert item in content, f"Terraform 缺少预期内容: {item}"
    # 安全组必须基于 remote_group_id（最小放行），不得出现 0.0.0.0/0
    assert "remote_group_id" in content
    assert "0.0.0.0/0" not in content, "安全组不得对 0.0.0.0/0 放行"


def test_terraform_no_hardcoded_secret():
    """Terraform 中不得出现硬编码密码/密钥字面量，凭据只能经变量注入。"""
    content = _read(TF_FILE)
    # 形如 password = "xxx" / secret_key = "xxx" 的字面量（排除 ${...} 插值）均视为违规
    hardcoded = re.compile(
        r'(?i)\b(password|secret|secret_key|access_key|token)\s*=\s*"(?!\$\{)[^"$]{3,}"'
    )
    match = hardcoded.search(content)
    assert match is None, f"检测到疑似硬编码密钥: {match.group(0) if match else ''}"
    # 凭据必须通过 var 引用注入
    assert "var.db_password" in content
    assert "var.redis_password" in content


# ---------------------------------------------------------------------------
# 3. Shell 语法检查
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("script", SHELL_SCRIPTS, ids=lambda p: p.name)
def test_shell_scripts_syntax(script: Path):
    """所有 Shell 脚本应通过 bash -n 语法检查。"""
    assert script.is_file(), f"脚本不存在: {script}"
    result = subprocess.run(
        ["bash", "-n", str(script)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"bash -n 失败:\n{result.stderr}"


def test_shell_scripts_no_hardcoded_secret():
    """Shell 脚本不得硬编码密码：凭据必须来自环境变量。"""
    provision = _read(PROVISION_SH)
    assert "${DB_PASSWORD" in provision
    assert "${REDIS_PASSWORD" in provision
    # 不应出现 password="明文" 形式的字面量赋值
    assert re.search(r'(?i)password\s*=\s*"[^"$]{3,}"', provision) is None


# ---------------------------------------------------------------------------
# 4. provision_rds_redis.sh --dry-run 演练
# ---------------------------------------------------------------------------
def test_provision_dry_run():
    """provision 脚本 --dry-run 应成功退出且仅打印计划，不创建资源。"""
    result = subprocess.run(
        ["bash", str(PROVISION_SH), "--dry-run", "--region", "cn-southwest-2"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"dry-run 退出码非 0:\n{result.stderr}"
    out = (result.stdout + result.stderr).lower()
    assert "dry-run" in out
    assert "rds" in out and ("dcs" in out or "redis" in out)
    # 演练不应真正创建资源（脚本输出中明确说明未创建）
    assert "未创建" in (result.stdout + result.stderr)


def test_provision_rejects_bad_args():
    """非法参数（不支持的引擎）应被拒绝并以非 0 退出。"""
    result = subprocess.run(
        ["bash", str(PROVISION_SH), "--dry-run", "--rds-engine", "oracle"],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0


# ---------------------------------------------------------------------------
# 5. deploy_followme.sh 600 权限校验与 dry-run
# ---------------------------------------------------------------------------
def test_deploy_rejects_insecure_env(tmp_path):
    """/etc/followme/env 权限非 600 时必须中止部署（退出码非 0）。"""
    env_file = tmp_path / "env"
    env_file.write_text("FOO=bar\n", encoding="utf-8")
    env_file.chmod(0o644)  # 权限过宽
    result = subprocess.run(
        ["bash", str(DEPLOY_SH), "--dry-run", "--env-file", str(env_file)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0, "权限非 600 时应拒绝部署"
    assert "600" in (result.stdout + result.stderr)


def test_deploy_dry_run_ok(tmp_path):
    """env 权限 600 时 --dry-run 应成功，并输出两类 systemd 单元与探活步骤。"""
    env_file = tmp_path / "env"
    env_file.write_text("FOO=bar\n", encoding="utf-8")
    env_file.chmod(0o600)
    result = subprocess.run(
        ["bash", str(DEPLOY_SH), "--dry-run", "--env-file", str(env_file)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"dry-run 应成功:\n{result.stderr}"
    out = result.stdout + result.stderr
    assert "followme.service" in out
    assert "followme-port80.service" in out
    assert "healthz" in out
    assert "脱敏" in out


# ---------------------------------------------------------------------------
# 6. 适配器 CRUD + 缓存
# ---------------------------------------------------------------------------
def test_store_crud():
    """适配器应支持 put / get / update / list_keys / delete 完整 CRUD。"""
    store = adapter.FollowMeStore()
    masked = {"name": "张三", "phone": "[PRIVACY:PHONE]", "email": "[PRIVACY:EMAIL]"}

    assert store.put("contacts", "u1", masked) is True
    got = store.get("contacts", "u1")
    assert got is not None and got["name"] == "张三"

    # 更新
    updated = dict(masked, name="李四")
    assert store.put("contacts", "u1", updated) is True
    assert store.get("contacts", "u1")["name"] == "李四"

    # 列表
    assert store.put("contacts", "u2", dict(masked, name="王五")) is True
    assert store.list_keys("contacts") == ["u1", "u2"]

    # 删除
    assert store.delete("contacts", "u1") is True
    assert store.get("contacts", "u1") is None
    assert store.list_keys("contacts") == ["u2"]


def test_store_cache_hit_and_fallback():
    """读路径应优先命中 Redis 缓存；缓存命中可正常返回。"""
    store = adapter.FollowMeStore()
    store.put("ns", "k", {"v": 1})
    assert store.redis.hits == 0
    # 首次 get 命中 put 时写入的缓存
    assert store.get("ns", "k") == {"v": 1}
    assert store.redis.hits == 1
    # 直删 RDS 后仍可由缓存返回，证明缓存生效
    store.rds.delete("ns", "k")
    assert store.get("ns", "k") == {"v": 1}


# ---------------------------------------------------------------------------
# 7. 零明文隐私守卫
# ---------------------------------------------------------------------------
PII_CASES = [
    ("PHONE", "13800138000"),
    ("ID_CARD", "110101199003077777"),
    ("EMAIL", "alice@example.com"),
    ("BANK_CARD", "6222021234567890123"),
]


@pytest.mark.parametrize("category,value", PII_CASES, ids=[c for c, _ in PII_CASES])
def test_privacy_block_pii(category, value):
    """未脱敏的各类 PII 明文必须在落库时被拦截。"""
    store = adapter.FollowMeStore()
    with pytest.raises(adapter.PrivacyViolation) as excinfo:
        store.put("contacts", "u-bad", {"field": value})
    assert category in excinfo.value.categories
    # 拦截后不应留下任何持久化痕迹
    assert store.get("contacts", "u-bad") is None


def test_privacy_block_nested_and_mixed():
    """嵌套字典中的明文 PII 也必须被深度扫描拦截。"""
    store = adapter.FollowMeStore()
    nested = {"profile": {"contact": {"phone": "13912345678"}}}
    with pytest.raises(adapter.PrivacyViolation):
        store.put("contacts", "u-nested", nested)
    # 占位符 + 普通文本混合：合法
    ok = {"profile": {"contact": {"phone": "[PRIVACY:PHONE]", "nick": "小明"}}}
    assert store.put("contacts", "u-ok", ok) is True


def test_privacy_placeholder_allowed():
    """仅含 [PRIVACY:*] 占位符的数据应被允许落库。"""
    store = adapter.FollowMeStore()
    masked = {
        "phone": "[PRIVACY:PHONE]",
        "id_card": "[PRIVACY:ID_CARD]",
        "email": "[PRIVACY:EMAIL]",
        "bank_card": "[PRIVACY:BANK_CARD]",
    }
    assert store.put("contacts", "u-masked", masked) is True
    assert store.get("contacts", "u-masked")["phone"] == "[PRIVACY:PHONE]"


def test_privacy_guard_detect_directly():
    """PrivacyGuard.detect 应正确分类且不误报占位符。"""
    guard = adapter.PrivacyGuard()
    assert guard.detect("13800138000") == ["PHONE"]
    assert guard.detect("[PRIVACY:PHONE]") == []
    assert guard.detect("联系我：[PRIVACY:EMAIL]，谢谢") == []
    assert "EMAIL" in guard.detect("邮箱 a@b.com")
