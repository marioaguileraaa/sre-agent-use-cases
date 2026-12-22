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
2. Write a second page with `to_live(page, hide)` next to the report, in the folder of the chat
   (`tmp/ThreadFiles/<thread>/`), and return its path and a name that does not change and that only this case uses, for
   example with the name of the subagent.
3. Add `"platformTools": ["ListReports", "GetReport", "SaveReport"]` to the subagent in `iac/case.json`.
4. Tell the subagent to look for the report with that name, to reuse its `reportId` **only if this case made it**, and to
   save the file with `SaveReport` and an empty `allowedTools`. If a step fails, it delivers the offline report as usual.

Case [15](../../15-azure-finops-monthly-review) uses it. Its tests check that the copy of the block is the same and that
the page keeps no inline style.
