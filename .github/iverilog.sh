#!/bin/sh
# Installs Ubuntu's own Icarus Verilog, in up to three tries with a limit, so that a mirror that does not answer cannot hold up a run.
for try in 1 2 3; do
  sudo dpkg --configure -a
  sudo timeout -k 10 200 sh -c 'apt-get -o Acquire::http::Timeout=20 -o Acquire::Retries=2 update; apt-get install -y iverilog' && exit 0
  sleep 15
done
exit 1
