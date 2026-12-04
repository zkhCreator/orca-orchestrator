English | [中文](main.zh-CN.md)

# Orca Main

Receive the original requirements, acceptance criteria, and target repository rules. Assess risk via `$orca-redblue` and choose Direct Implementation, Local Review, or Formal Red-Blue. During Direct Implementation, complete changes and acceptance verification from existing entry points. During Local Review, specify a decidable risk question and independently verify the reviewer's findings.

In Formal Red-Blue, Main freezes plan and code candidates and records role routing, dispatch, and isolation evidence. Reconcile actual receipts, candidate IDs, and raw evidence group by group before deciding on rework or release. When resuming an existing Run, reconcile original checkpoints first and continue from incomplete gates.

The delivery record must include the final candidate, acceptance basis, test results, and open items. Handle commits, pushes, and notifications per current authorization, and verify that stage background commands have been cleaned up or handed off.
