"""Phone numbers in the form WhatsApp links (wa.me) need."""


def whatsapp_digits(phone):
    """A phone number as wa.me expects it: digits only, with the country code (Rwanda's 250 for a leading 0)."""
    digits = ''.join(ch for ch in (phone or '') if ch.isdigit())
    if digits.startswith('00'):
        digits = digits[2:]
    elif digits.startswith('0'):
        digits = '250' + digits[1:]
    return digits if len(digits) >= 9 else ''
