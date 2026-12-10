def total(subtotal: float, rate: float) -> float:
    tax = round(subtotal * rate, 2)
    return round(subtotal + tax, 2)
