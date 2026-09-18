# Email pilot plan (draft mode)

A two-week pilot of the email auto-reply channel with the Graduate School, designed so that no student ever receives an unreviewed answer. The channel is built and safety-gated ([runbook](runbook.md), email section) but has never processed real inquiries; this pilot produces the first real-world labeled data.

## Setup

- A dedicated mailbox (for example `gradassistant@usm.edu` or a subaddress of the existing inquiries box), forwarded or CC'd from the normal inquiries address by the coordinator. The worker never touches the primary mailbox.
- `EMAIL_MODE=draft` for the entire pilot. Every generated reply lands in the mailbox's Drafts folder; nothing is sent by the system. The SMTP sender refuses to transmit in draft mode at the code level, not just by configuration.
- `LOOKBACK_HOURS=24` and the standard no-reply blocklist.
- The worker runs on the deployment host once hosting is re-established (#12). Until then a supervised laptop session during business hours is acceptable for the pilot, since draft mode has no unattended risk.

## Coordinator workflow, per email

1. Open the draft the assistant prepared next to the student's email.
2. Choose one action: send as-is, edit then send, or discard and write from scratch.
3. Fill one row in the correction log (a shared spreadsheet):

| Field | Values |
|---|---|
| date | |
| question topic | free text, a few words |
| action | sent-as-is / edited / discarded |
| what was wrong | blank if sent as-is; one sentence otherwise |
| confidence shown | copied from the draft footer |

Target time per row: under 30 seconds. The log is the deliverable; the draft review itself is work the coordinator would do anyway.

## What the pilot measures

- **Draft acceptance rate**: sent-as-is / total. The headline number.
- **Edit severity**: of the edited drafts, how many edits were factual corrections versus tone or formatting.
- **Confidence usefulness**: whether the confidence score separates accepted drafts from discarded ones. This is exactly the (confidence, was-it-correct) data that calibration (#40) needs.
- **Coverage**: what fraction of real inquiries the corpus can answer at all, and the topics it cannot (feeds corpus growth, with the same shape as the question analytics log).

## Exit criteria

At the end of two weeks:

- **75 percent or more sent-as-is, and no factual correction among the edits**: bring the auto-send conversation to the Graduate School, proposing `EMAIL_MODE=send` with `SEND_THRESHOLD` set from the calibration data rather than the current uncalibrated 0.80.
- **50 to 75 percent sent-as-is, or few factual corrections**: continue in draft mode, fix the failure topics (corpus gaps, scope conflicts), rerun the pilot for another two weeks.
- **Below 50 percent, or any confidently wrong draft about admissions requirements**: stop, treat the correction log as the bug list, and do not raise auto-send again until a rerun clears the middle band.

A confidently wrong draft (high confidence, factually wrong) is weighted far more heavily than a discarded draft, because it is the failure mode auto-send would expose to students.

## Dependencies and follow-ups

- Hosting for unattended operation: #12.
- Correction log rows become calibration pairs: #40.
- Topics the corpus could not answer feed the next ingest, alongside the question analytics log (#46, shipped).
