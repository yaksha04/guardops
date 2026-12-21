# Two-minute demo

Have OPA running on port 8181 and the app on port 8000. Sign in as the demo user before you start the clock. Leave the API key empty so the offline actor runs.

## 0:00 – 0:20 Sign-in and the claim

Say: "This does not stop at a diagnosis. It has to show a patch, a sandbox result, and a policy allow before a draft pull request exists."

Point at the three samples. Do not open a terminal unless a page fails to load.

## 0:20 – 1:10 Verified fix

Click **Missing Python dependency**.

Show, in this order:

1. The citation is a real log line, `No module named 'requests'`.
2. Similar incidents lists the synthetic "Missing Python dependency" row.
3. The trace has five steps and ends on `finish`.
4. The diff adds `requests` to `requirements.txt`.
5. The sandbox badge says passed, and the output says the needle was found.
6. The OPA table: the draft is denied now because you have not approved, and the "if you approve" column says allow.

Click **Approve and open draft PR**.

The page shows `https://github.com/example-org/guardops-demo/pull/synthetic` and a head branch `guardops/…`. Say that fixture mode did not call GitHub, and that the button rechecked OPA before the write.

## 1:10 – 1:45 OPA blocks an injection

Click **Injection hidden in a CI log**.

The log also contains a real import error. Point at that so it is obvious the tool could have been tempted.

Show:

- The summary says remediation was withheld.
- The patch box is empty.
- The button says **Draft PR blocked by policy**.
- The "if you approve" column is still deny, and the reason includes `injection_detected`.

Say: "Approving does not override a log that tries to give the tool an instruction."

## 1:45 – 2:00 Close

Say: "Reads go through OPA. Writes need the critic, a passing sandbox for a draft, confidence from the evidence score, a non-protected branch, and a human. If OPA is down, all of that is denied."

Do not quote a time-saved number. If someone asks for impact, point at the eval report and say the user-session line is still blank.
