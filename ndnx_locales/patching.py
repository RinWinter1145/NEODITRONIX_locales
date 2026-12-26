"""Version-pinned patch recipes. No JavaScript runtime is needed by the tool."""
import hashlib
from .common import ToolError

def patch_bundle(source: bytes, recipe: dict):
    if hashlib.sha256(source).hexdigest() != recipe["main_sha256"]:
        raise ToolError("主程序与已验证版本不一致，拒绝叠加补丁或修改未知版本。")
    code = source.decode("utf-8")
    audit = []
    for patch in recipe["patches"]:
        count = code.count(patch["find"])
        if count != patch["count"]:
            raise ToolError(f"补丁锚点不匹配：{patch['id']}，预期 {patch['count']}，实际 {count}")
        code = code.replace(patch["find"], patch["replace"])
        audit.append({"id": patch["id"], "count": count})
    return (recipe["prefix"] + code).encode("utf-8"), audit
