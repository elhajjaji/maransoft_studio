# Resource booking

I want an application that lets people book shared resources (rooms, vehicles, equipment) without conflicts.

## For whom?
- **Staff**: look for a free resource and book it.
- **Resource managers**: manage the catalogue, unavailability periods and bookings.

## What it must do
- Resource catalogue: name, type, location, capacity, equipment, optional photo.
- Calendar view by day and by week, showing free and taken slots.
- Book a slot, change or cancel one's own booking.
- Block a resource (maintenance, closure) for a period.
- My bookings: upcoming and past.

## Important data and rules
- Two bookings of the same resource cannot overlap.
- A booking lasts at most one day; longer ones need the manager's approval.
- No booking in the past; cancellation at the latest 1 hour before the start.

## Desired look
- The calendar is the main screen: clear, compact, usable on a tablet.
- One colour per resource type.

## Out of scope (for now)
- Sync with personal calendars.
- Internal billing.
