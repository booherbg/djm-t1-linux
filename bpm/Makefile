CC      ?= cc
CFLAGS  ?= -O2 -Wall -Wextra
PREFIX  ?= /usr/local

all: djmt1-bpm

djmt1-bpm: djmt1_bpm.c djmt1_key.c djmt1_bpm.h djmt1_needle.h
	$(CC) -std=c11 $(CFLAGS) -o $@ $< -lm

install: djmt1-bpm
	install -Dm755 djmt1-bpm $(DESTDIR)$(PREFIX)/bin/djmt1-bpm

clean:
	rm -f djmt1-bpm

.PHONY: all install clean
