#!/bin/sh
# Installs Ubuntu's own Icarus Verilog. On GitHub's machines apt-get has hung for hours, twice in one night, so it gets three tries with a limit.
for try in 1 2 3; do
  sudo dpkg --configure -a
  sudo timeout -k 10 200 sh -c 'apt-get -o Acquire::http::Timeout=20 -o Acquire::Retries=2 update; apt-get install -y iverilog' && exit 0
  sleep 15
done
exit 1
