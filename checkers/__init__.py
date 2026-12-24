"""Protocol checkers and device models, written from the protocol standards only.

Nothing here knows about the chip, its compiler or its RTL, and only the standard library is used.

Checkers take a pin trace and return the decoded data and a list of rule violations:

    from checkers.trace import Trace
    from checkers import uart, spi, i2c

    trace = Trace.from_samples(rows, period_ns)     # one {signal: 0 or 1} for each clock
    report = uart.check(trace, 115200, "txd")
    report.data, report.ok, report.violations       # each violation has a time in ns, a rule and a text

Every module has a table RULES that names the clause each rule comes from. An open-drain wire is checked as the level of the
wire, Trace.wired_and builds it from its drivers.

Device models react to pins and can be called by any simulator, see models/base.py. cores/bench/shell_sim.py does it from cocotb,
bench.py joins models without a simulator.

Tests: python -m pytest checkers
"""
