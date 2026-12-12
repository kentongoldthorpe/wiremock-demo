# pocket-term: a tiny terminal chat client for escape-room pocket devices.
#
#   make          build the app            -> build/pocket
#   make mock     run WireMock as a fake hub on :8080 (demo stubs)
#   make run      run the app against the fake hub
#   make test     start a throwaway WireMock and run the C tests against it

CC      ?= cc
CFLAGS  ?= -O2 -g
CFLAGS  += -std=c11 -Wall -Wextra -D_DEFAULT_SOURCE
# cJSON is vendored in src/ (cJSON.c + cJSON.h), so it is compiled in, not linked.
HUB_SRC  = src/hub.c src/cJSON.c
HUB_HDR  = src/hub.h src/cJSON.h

# Ask pkg-config for linker flags where it exists (Linux, the Pi). Where it
# doesn't (a stock Mac), fall back to the plain library names.
LIBS_CURL    := $(shell pkg-config --libs libcurl 2>/dev/null)
LIBS_NCURSES := $(shell pkg-config --libs ncursesw 2>/dev/null)
ifeq ($(strip $(LIBS_CURL)),)
LIBS_CURL := -lcurl
endif
ifeq ($(strip $(LIBS_NCURSES)),)
LIBS_NCURSES := -lncurses
endif
LIBS_HUB = $(LIBS_CURL) -lm
LIBS_UI  = $(LIBS_NCURSES) -lpthread

all: build/pocket

build/pocket: src/main.c $(HUB_SRC) $(HUB_HDR) | build
	$(CC) $(CFLAGS) -o $@ src/main.c $(HUB_SRC) $(LIBS_HUB) $(LIBS_UI)

build/test_hub: tests/test_hub.c $(HUB_SRC) $(HUB_HDR) | build
	$(CC) $(CFLAGS) -Isrc -o $@ tests/test_hub.c $(HUB_SRC) $(LIBS_HUB)

build:
	mkdir -p build

mock:
	scripts/wiremock.sh demo

run: build/pocket
	build/pocket

test: build/test_hub
	scripts/run-tests.sh

clean:
	rm -rf build

.PHONY: all mock run test clean
