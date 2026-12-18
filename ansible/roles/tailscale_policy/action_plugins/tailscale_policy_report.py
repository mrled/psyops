"""Render policy comparisons through Ansible's native diff callback."""

from ansible.errors import AnsibleActionFail
from ansible.plugins.action import ActionBase


class ActionModule(ActionBase):
    _supports_check_mode = True
    _requires_connection = False

    def run(self, tmp=None, task_vars=None):
        result = super().run(tmp, task_vars)
        before = self._task.args.get("before")
        after = self._task.args.get("after")
        if not isinstance(before, str) or not isinstance(after, str):
            raise AnsibleActionFail("before and after must be policy text strings")

        # Match the role's comparison while retaining interior whitespace/comments.
        before = before.strip() + "\n"
        after = after.strip() + "\n"
        differs = before != after
        result.update(
            _ansible_verbose_always=True,
            changed=differs,
            msg=(
                "Policy validation passed. Policy text "
                + ("differs from" if differs else "matches")
                + " the live policy. "
                + (
                    "Check mode; no policy will be saved."
                    if self._task.check_mode
                    else "Will apply if different."
                )
            ),
        )
        if differs:
            result["diff"] = {
                "before_header": "live Tailnet policy",
                "after_header": "proposed Tailnet policy",
                "before": before,
                "after": after,
            }
        return result
