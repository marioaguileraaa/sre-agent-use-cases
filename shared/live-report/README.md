# Reports in the portal (Live Reports)

The cases write an offline HTML report. Azure SRE Agent can also keep a report in the portal, on its **Live Reports**
page, with a link that you can share: a [Live Report](https://learn.microsoft.com/azure/sre-agent/live-reports) (preview).

[`live_report.py`](live_report.py) turns the offline page into one with the same look. The viewer of the portal has a
strict content security policy, so the function:

- writes `{REPORT_NONCE}` in every `<style>` and `<script>`, where the portal puts a value for each view;
- turns each style attribute into a rule of the style sheet, because the viewer refuses inline styles;
- hides what the viewer blocks, such as the print and download buttons. The offline file keeps them.

## Use it in a case

1. Copy the block between `@@LIVE-REPORT-BEGIN@@` and `@@LIVE-REPORT-END@@` into the tool. A tool is one file that you
   can paste into the portal, so it cannot import a module.
2. Write a second page with `to_live(page, hide)` next to the report, in the folder of the chat, and return its path
   with a name and a description that never change. Return the path from `tmp/ThreadFiles/<thread>/` on: `SaveReport`
   does not find an absolute one. The name is only for this case, for example with the name of the subagent, and the
   description says which tool makes it.
3. Add `"platformTools": ["ListReports", "SaveReport"]` to the subagent in `iac/case.json`. A case with its own script
   adds both tools to the subagent there, and saves it again without them if the agent does not have them.
4. Tell the subagent to look for that name with `ListReports`. No report has it: create it. Exactly one has that name **and
   that description**: update it, with its `id` as `reportId`. Anything else belongs to somebody: save nothing and say it.
   `SaveReport` gets that path exactly as `htmlPath`, the same name, the same description and an empty `allowedTools`.
   If a step fails, the subagent delivers the offline report as usual.

`GetReport` is not needed: it returns the same fields as `ListReports` and the path of the page, not its content.

Cases [11](../../11-fabric-finops-chargeback) and [15](../../15-azure-finops-monthly-review) use it. Their tests check that
the copy of the block is the same and that the page keeps no inline style.
