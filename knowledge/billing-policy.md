# ContosoPay — Billing and refund policy (internal)

## Principles
1. Support agents (human or AI) **never promise** a refund, a credit or a price change. They may only **propose** it for review.
2. Every refund requires **human approval** by the billing team, whatever the amount.
3. Never ask customers for full card numbers, CVV or passwords. If a customer shares such data, do not repeat it.

## Duplicate charges
- A duplicate charge = two charges for the **same invoice** and the **same amount** for the same customer.
- Verify with the billing tool (`check_duplicate_charges`) before proposing anything.
- If confirmed: propose a refund of the duplicate charge (one charge) → status `pending_approval`.

## Payment disputes (paid but shown as overdue)
- Ask for the bank transfer reference and date. Do not change invoice status yourself.
- Escalate to the billing team.

## Wrong amount / plan mismatch
- Compare the invoice amount with the customer's plan (Starter 49, Business 249, Enterprise 1 290).
- If they differ, escalate to the billing team with both values.

## Cancellation refunds
- Unused days are refunded only after review (pro-rata). Escalate.

## Response template (billing)
- Acknowledge the issue, state what was verified, state the next step ("our billing team will review…"), give no promise and no timeline beyond "within 2 business days".
