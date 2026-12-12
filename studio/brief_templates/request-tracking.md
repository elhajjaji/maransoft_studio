# Request tracking with approval

I want an application that lets people submit requests, get them approved and follow their progress.

## For whom?
- **Requesters**: submit a request and follow where it stands.
- **Approvers**: accept or reject, with a comment.
- **Handlers**: process accepted requests and close them.

## What it must do
- Submit a request: subject, category, urgency, description, optional attachment.
- Workflow: draft → submitted → accepted or rejected → in progress → closed.
- Request list with filters (status, category, requester, period) and search.
- History of each request: who did what, and when.
- Dashboard: pending requests, average lead times, overdue requests.

## Important data and rules
- A rejection requires a comment.
- A submitted request can no longer be edited, unless it goes back to draft.
- An urgent request not handled after 2 working days is flagged as overdue.

## Desired look
- Plain and readable, designed for daily office use.
- Clearly distinct statuses (colour and label), with the queue of pending requests highlighted.

## Out of scope (for now)
- Email notifications.
- Connection to the company directory.
