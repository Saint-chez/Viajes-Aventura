import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Tuple, Union
import bcrypt

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PASSWORD_UPPER_REGEX = re.compile(r"[A-Z]")
PASSWORD_LOWER_REGEX = re.compile(r"[a-z]")
PASSWORD_DIGIT_REGEX = re.compile(r"\d")


def hash_password(password: str, rounds: int = 12) -> str:
    """Genera un hash bcrypt con salt aleatorio usando la librería oficial bcrypt."""
    if not isinstance(password, str):
        raise ValueError("La contraseña debe ser texto.")
    if len(password) < 8 or len(password) > 72:
        raise ValueError("La contraseña debe tener entre 8 y 72 caracteres.")
    if not (
        PASSWORD_UPPER_REGEX.search(password)
        and PASSWORD_LOWER_REGEX.search(password)
        and PASSWORD_DIGIT_REGEX.search(password)
    ):
        raise ValueError(
            "La contraseña debe incluir al menos una mayúscula, una minúscula y un número."
        )
    hashed_bytes = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=rounds))
    return hashed_bytes.decode("utf-8")


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifica contraseña en texto plano contra un hash bcrypt."""
    if not isinstance(password, str) or not isinstance(stored_hash, str):
        return False
    if not password or not stored_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), stored_hash.encode("utf-8"))
    except ValueError:
        return False


def validate_non_empty_text(value: str, field_name: str, min_len: int = 2, max_len: int = 255) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} debe ser texto.")
    cleaned = " ".join(value.strip().split())
    if len(cleaned) < min_len or len(cleaned) > max_len:
        raise ValueError(f"{field_name} debe tener entre {min_len} y {max_len} caracteres.")
    return cleaned


def validate_email(email: str) -> str:
    if not isinstance(email, str):
        raise ValueError("El correo debe ser texto.")
    cleaned = email.strip().lower()
    if not EMAIL_REGEX.match(cleaned) or len(cleaned) > 180:
        raise ValueError("Correo electrónico no válido.")
    return cleaned


def validate_positive_int(value: int, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field_name} debe ser un entero mayor que 0.")
    return value


def validate_non_negative_decimal(
    value: Union[str, int, float, Decimal], field_name: str
) -> Decimal:
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field_name} debe ser un monto numérico válido.")
    if dec.is_nan() or dec.is_infinite() or dec < Decimal("0.00"):
        raise ValueError(f"{field_name} no puede ser negativo.")
    return dec.quantize(Decimal("0.01"))


def validate_date_range(
    start_date: Union[date, str], end_date: Union[date, str]
) -> Tuple[date, date]:
    if isinstance(start_date, date):
        start_dt = start_date
    elif isinstance(start_date, str):
        try:
            start_dt = date.fromisoformat(start_date.strip())
        except ValueError:
            raise ValueError("La fecha de inicio debe tener formato YYYY-MM-DD.")
    else:
        raise ValueError("Fecha de inicio inválida.")

    if isinstance(end_date, date):
        end_dt = end_date
    elif isinstance(end_date, str):
        try:
            end_dt = date.fromisoformat(end_date.strip())
        except ValueError:
            raise ValueError("La fecha de fin debe tener formato YYYY-MM-DD.")
    else:
        raise ValueError("Fecha de fin inválida.")

    if start_dt > end_dt:
        raise ValueError("La fecha de inicio no puede ser posterior a la fecha de fin.")
    return start_dt, end_dt