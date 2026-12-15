from datetime import datetime, timedelta, timezone

LIMA = timezone(timedelta(hours=-5))  # zona fija (Peru no tiene horario de verano): evita pytz/tzdata


def parsear_horas(texto):
    """'08:00,16:00' -> [time(8,0), time(16,0)]."""
    return [datetime.strptime(h.strip(), "%H:%M").time() for h in texto.split(",") if h.strip()]


def horario_vencido(ultimo, ahora, horas):
    """True si algun horario H (hora de Lima) cumple ultimo < H <= ahora.
    Recorre dia por dia desde el ultimo envio: asi, si la PC estuvo apagada y se saltaron
    uno o varios horarios, al encender sigue habiendo uno 'vencido' y se envia lo pendiente."""
    ultimo, ahora = ultimo.astimezone(LIMA), ahora.astimezone(LIMA)
    dia = ultimo.date()
    while dia <= ahora.date():
        if any(ultimo < datetime.combine(dia, h, tzinfo=LIMA) <= ahora for h in horas):
            return True
        dia += timedelta(days=1)
    return False
