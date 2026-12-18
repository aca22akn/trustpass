"""Refundable card hold: Stripe test mode if STRIPE_SECRET_KEY is a test key, otherwise simulated."""
from __future__ import annotations

import os
import secrets


def place_hold(amount_gbp: float) -> dict:
    """Returns {placed, amount, mode, ref, note}. Never raises."""
    key = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if key and not key.startswith(("sk_test_", "rk_test_")):
        note = "Not a Stripe test-mode key, so it was not used; simulated instead"
    elif key:
        try:
            import stripe

            stripe.api_key = key
            intent = stripe.PaymentIntent.create(
                amount=int(round(amount_gbp * 100)),
                currency="gbp",
                capture_method="manual",  # authorise only; released if never captured
                payment_method="pm_card_visa",  # Stripe test card
                payment_method_types=["card"],
                confirm=True,
                description="TrustPass refundable pre-order hold",
            )
            if intent.status == "requires_capture":
                return {"placed": True, "amount": amount_gbp, "mode": "Stripe test-mode hold",
                        "ref": intent.id, "note": ""}
            note = f"Stripe returned status '{intent.status}'"
        except Exception as e:  # any Stripe/network problem -> simulate so the demo continues
            note = f"Stripe unavailable ({type(e).__name__}); simulated instead"
    else:
        note = ""
    return {"placed": True, "amount": amount_gbp, "mode": "simulated hold",
            "ref": "sim_" + secrets.token_hex(4), "note": note}
