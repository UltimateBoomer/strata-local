#!/bin/sh
# The deployment-local settings of .env (gitignored; the Makefile reads it with `-include .env`, `podman compose` reads
# it for compose.yaml) that decide which Podman a script talks to. A script run by hand gets no .env from make, so it
# would otherwise act on the local machine while the deployment runs on a remote one.
#
# Sourced, not run: dotenv_container_env <repository root> exports CONTAINER_CONNECTION and CONTAINER_HOST when they
# are not already in the environment, which wins, as it does for make (MAKEFLAGS += -e). Plain NAME=value lines: no
# quoting, no shell expansion; a value may be wrapped in single or double quotes, and a trailing CR (a file written on
# Windows) is ignored.
dotenv_container_env() {
  file=$1/.env
  [ -f "$file" ] || return 0
  for name in CONTAINER_CONNECTION CONTAINER_HOST; do
    eval "current=\${$name:-}"
    if [ -n "$current" ]; then continue; fi        # the environment wins, as it does for make
    value=$(dotenv_value "$name" "$file")
    if [ -z "$value" ]; then continue; fi           # an unset name stays unset, not exported empty
    export "$name=$value"
  done
}

# dotenv_value <name> <file>: the value of the last line that sets <name>, unwrapped of its quotes.
dotenv_value() {
  sed -n -e "s/^$1=//p" "$2" | tail -n 1 |
    sed -e 's/\r$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}
