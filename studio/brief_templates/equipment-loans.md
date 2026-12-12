# Equipment inventory and loans

I want an application that keeps the equipment inventory and tracks loans and returns.

## For whom?
- **Equipment managers**: keep the inventory, record loans and returns.
- **Borrowers**: see the available equipment and their current loans.

## What it must do
- Inventory: number, type, model, condition (new, good, worn, out of service), location.
- Record a loan (item, borrower, expected return date) and its return (condition observed).
- List of current loans and overdue loans, clearly visible.
- History per item and per borrower.
- Simple statistics: most borrowed equipment, availability rate.

## Important data and rules
- An item already on loan or out of service cannot be lent.
- A loan lasts 30 days at most.
- On return, a worse condition is recorded with a comment.

## Desired look
- Efficient at a service desk: fast search, large "Lend" and "Return" actions.
- Overdue loans flagged unambiguously.

## Out of scope (for now)
- Barcode scanning.
- Ordering new equipment.
