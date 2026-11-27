#!/bin/sh
cd "$(dirname "$0")/.." && mkdir -p .pio/host && g++ -std=c++17 -Wall -Wextra -Wpedantic -Werror -Iinclude test/host/test_core.cpp -o .pio/host/test_core && .pio/host/test_core
