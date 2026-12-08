from snmp_manager import LecturaContador, calcular_tasa


def test_tasa_por_delta_no_es_el_contador():
    tasa = calcular_tasa(
        LecturaContador(0, 0, 100, 0.0),
        LecturaContador(5000, 2500, 300, 2.0),
    )
    assert tasa.discontinuidad is False
    assert tasa.rx_bps == 20_000
    assert tasa.tx_bps == 10_000
    assert tasa.rx_bps != 5000


def test_contador_que_retrocede_no_da_velocidad_negativa():
    tasa = calcular_tasa(
        LecturaContador(1000, 800, 100, 0.0),
        LecturaContador(10, 900, 300, 2.0),
    )
    assert tasa.discontinuidad is True
    assert tasa.rx_bps is None
    assert tasa.tx_bps is None
    assert (tasa.rx_bps or 0) >= 0


def test_sysuptime_que_baja_anula_el_intervalo():
    tasa = calcular_tasa(
        LecturaContador(100, 100, 50_000, 0.0),
        LecturaContador(5_000, 5_000, 10, 2.0),
    )
    assert tasa == calcular_tasa(
        LecturaContador(100, 100, 50_000, 0.0),
        LecturaContador(5_000, 5_000, 10, 2.0),
    )
    assert tasa.discontinuidad is True
    assert tasa.rx_bps is None


def test_el_desbordamiento_de_32_bits_no_se_compensa():
    anterior = 100
    actual = 50
    tasa = calcular_tasa(
        LecturaContador(anterior, anterior, 10, 0.0),
        LecturaContador(actual, actual, 20, 1.0),
    )
    compensada = ((2**32 - anterior + actual) * 8) / 1
    assert tasa.rx_bps is None
    assert tasa.rx_bps != compensada


def test_sin_muestra_previa_no_hay_tasa():
    tasa = calcular_tasa(
        LecturaContador(None, None, None, 0.0),
        LecturaContador(10, 10, 10, 1.0),
    )
    assert tasa.discontinuidad is False
    assert tasa.rx_bps is None
