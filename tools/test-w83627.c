/*-
 * SPDX-License-Identifier: BSD-2-Clause
 * Copyright (c) 2026 Abdelmonem Awad <eg2@live.com>
 * Origin: os-fanctl (https://github.com/AbdelmonemAwad/os-fanctl).
 *
 * Run on FreeBSD: cc -o test-w83627 tools/test-w83627.c && ./test-w83627
 * Port access is simulated; this test does not touch the hardware.
 */
#include <sys/types.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <machine/cpufunc.h>
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

static char test_state_dir[] = "/tmp/fanctl-w83627-test.XXXXXXXX";
static char test_lock_path[256];
static uint8_t registers[8][256];
static uint8_t bank, index_reg;
static int ignore_duty_writes, force_automatic;
static int delay_duty_writes, pending_duty, sleep_interrupt, sleep_failure, sleep_calls;
static uint8_t pending_value;

static int test_ioctl(int fd, unsigned long request, ...);
#ifdef FANCTL_DC_DIAGNOSTIC
static uid_t test_uid;
static uid_t test_getuid(void) { return test_uid; }
#define getuid test_getuid
#endif

static int
test_nanosleep(const struct timespec *request, struct timespec *remaining)
{
	sleep_calls++;
	if (sleep_calls == 1 && delay_duty_writes)
		assert(request->tv_sec == 0 && request->tv_nsec == 100000000);
	if (sleep_failure) {
		errno = EINVAL;
		return (-1);
	}
	if (sleep_interrupt) {
		sleep_interrupt = 0;
		remaining->tv_sec = 0;
		remaining->tv_nsec = 40000000;
		errno = EINTR;
		return (-1);
	}
	if (sleep_calls == 2 && delay_duty_writes)
		assert(request->tv_sec == 0 && request->tv_nsec == 40000000);
	if (pending_duty) {
		registers[0][0x61] = pending_value;
		pending_duty = 0;
	}
	return (0);
}

static uint8_t
test_inb(unsigned port)
{
	assert(port == 0xa06);
	return (registers[bank][index_reg]);
}

static void
test_outb(unsigned port, uint8_t value)
{
	if (port == 0xa05)
		index_reg = value;
	else {
		assert(port == 0xa06);
		if (index_reg == 0x4e) {
			assert(value < 8);
			bank = value;
		} else {
			if (bank == 0 && index_reg == 0x61 && ignore_duty_writes) {
				if (force_automatic)
					registers[0][0x62] |= 0x10;
				return;
			}
			if (bank == 0 && index_reg == 0x61 && delay_duty_writes) {
				pending_value = value;
				pending_duty = 1;
				return;
			}
			if (bank == 0 &&
			    ((index_reg == 0x01 && (registers[0][0x04] & 0x01)) ||
			     (index_reg == 0x03 && (registers[0][0x04] & 0x02)) ||
			     (index_reg == 0x11 && (registers[0][0x12] & 0x01)) ||
			     (index_reg == 0x61 && (registers[0][0x62] & 0x40))))
				value = (value & 0xfc) | (registers[0][index_reg] & 3);
			registers[bank][index_reg] = value;
		}
	}
}

#define STATE_DIR test_state_dir
#define LOCK_FILE test_lock_path
#define FLOOR_FILE "/nonexistent/fanctl-floor"
#define DEV_SUPERIO "/dev/null"
#define DEV_IO "/dev/null"
#define ioctl test_ioctl
#define inb test_inb
#define outb test_outb
#define nanosleep test_nanosleep
#define main fanctl_io_main
#include "../src/fanctl-io/fanctl-io.c"
#undef main
#ifdef FANCTL_DC_DIAGNOSTIC
#undef getuid
#endif

static int
test_ioctl(int fd, unsigned long request, ...)
{
	struct superiocmd *cmd;
	va_list ap;

	(void)fd;
	assert(request == SUPERIO_CR_READ);
	va_start(ap, request);
	cmd = va_arg(ap, struct superiocmd *);
	va_end(ap);
	switch (cmd->cr) {
	case 0x20: cmd->val = 0xa0; break;
	case 0x21: cmd->val = 0x25; break;
	case 0x30: cmd->val = 1; break;
	case 0x60: cmd->val = 0x0a; break;
	case 0x61: cmd->val = 0; break;
	default: assert(0);
	}
	return (0);
}

#ifdef FANCTL_DC_DIAGNOSTIC
static void
expect_diagnostic_refusal(unsigned channel, unsigned pct, int code)
{
	int status;
	pid_t child;

	fflush(stdout);
	child = fork();
	assert(child >= 0);
	if (child == 0) {
		cmd_duty(channel, pct);
		_exit(0);
	}
	assert(waitpid(child, &status, 0) == child);
	assert(WIFEXITED(status) && WEXITSTATUS(status) == code);
}
#endif

int
main(void)
{
	struct ident w836 = { .chip = &chips[NCHIPS - 1], .devid = 0xa025,
	    .idx_port = 0xa05, .dat_port = 0xa06 };
	struct ident nct = { .chip = &chips[0], .devid = 0xc562 };
	const uint8_t masks[] = { 0x0c, 0x30, 0x06, 0x30 };
	const uint8_t output_masks[] = { 0x01, 0x02, 0x01, 0x40 };
	const unsigned shifts[] = { 2, 4, 1, 4 };
	const uint16_t fan_regs[] = { 0x28, 0x29, 0x2a, 0x3f, 0x553 };
	const unsigned expected_rpm[] = { 421, 3375, 105, 421, 210 };
	struct saved saved;
	uint16_t first;
	unsigned channel, reg, mode;
	int stable;
	int pipefd[2], status;
	pid_t child;
	ssize_t bytes;
	char output[1024];
	FILE *fp;
	char path[256];

	for (channel = 1; channel <= 4; channel++) {
		assert(fan_mode_mask(&w836, channel) == masks[channel - 1]);
		for (reg = 0; reg <= 255; reg++) {
			assert(w83627_output_dc(channel, (uint8_t)reg) ==
			    ((reg & output_masks[channel - 1]) != 0));
			for (mode = 0; mode < 4; mode++) {
				uint8_t result = fan_mode_byte(&w836, channel,
				    (uint8_t)reg, (uint8_t)mode);
				assert((result & ~masks[channel - 1]) ==
				    (reg & ~masks[channel - 1]));
				assert(fan_mode_read(&w836, channel, result) == mode);
				assert((result & masks[channel - 1]) ==
				    mode << shifts[channel - 1]);
			}
		}
	}
	assert(fan_mode_byte(&nct, 1, 0xf5, 2) == 0x25);
	assert(fan_mode_read(&nct, 1, 0x25) == 2);
	for (unsigned pct = 1; pct <= 100; pct++) {
		uint8_t raw = w83627_dc_raw(pct, 2);
		assert((raw & 3) == 2);
		assert((raw >> 2) * 100 >= pct * 63);
		assert(w83627_dc_pct(raw) >= pct);
	}
	assert(w83627_dc_pct(0xfe) == 100);

	registers[0][0x47] = 0x90;
	registers[0][0x4b] = 0xc0;
	registers[0][0x5d] = 0xa0;
	registers[0][0x59] = 0x89;
	registers[0][0x4c] = 0x80;
	for (channel = 0; channel < 5; channel++) {
		registers[fan_regs[channel] >> 8][fan_regs[channel] & 0xff] = 100;
		assert(ec_tach_w83627(&w836, fan_regs[channel], &stable, &first) ==
		    expected_rpm[channel]);
		assert(stable && first == expected_rpm[channel]);
	}
	registers[5][0x53] = 255;
	assert(ec_tach_w83627(&w836, 0x553, &stable, &first) == 0);

	assert(mkdtemp(test_state_dir) != NULL);
	assert(snprintf(test_lock_path, sizeof(test_lock_path), "%s/lock",
	    test_state_dir) > 0);
#ifdef FANCTL_DC_DIAGNOSTIC
	registers[0][0x04] = 0x12;
	registers[0][0x03] = 0x6e;
	test_uid = 1000;
	expect_diagnostic_refusal(2, 0, EX_NOPERM_);
	test_uid = 0;
	expect_diagnostic_refusal(1, 0, EX_DUTY_);
	expect_diagnostic_refusal(2, 25, EX_DUTY_);
	registers[0][0x04] = 0x10;
	expect_diagnostic_refusal(2, 0, EX_POLICY_);
	assert(!state_load(2, &w836).valid);
	registers[0][0x04] = 0x12;
	cmd_duty(2, 0);
	assert((registers[0][0x03] & 0xfc) == 0);
	assert((registers[0][0x04] & 0x30) == 0);
	assert(state_load(2, &w836).valid);
	cmd_release(2);
	assert(registers[0][0x04] == 0x12 && registers[0][0x03] == 0x6e);
	assert(!state_load(2, &w836).valid);
	assert(unlink(test_lock_path) == 0);
	assert(rmdir(test_state_dir) == 0);
	puts("DC diagnostic zero and restore test passed");
	return (0);
#endif
	assert(state_save_once(3, 2, 170, w836.devid, 1) == 1);
	assert(state_save_once(3, 0, 255, w836.devid, 0) == 0);
	saved = state_load(3, &w836);
	assert(saved.valid && saved.fingerprinted && saved.has_output);
	assert(w83627_saved_usable(&saved));
	assert(saved.mode == 2 && saved.duty == 170 && saved.output_dc == 1);
	saved.mode = 4;
	assert(!w83627_saved_usable(&saved));
	state_forget(3);
	state_path(3, path, sizeof(path));
	fp = fopen(path, "w");
	assert(fp != NULL);
	assert(fprintf(fp, "0 255 a025\n") > 0);
	assert(fclose(fp) == 0);
	saved = state_load(3, &w836);
	assert(saved.valid && !saved.has_output && !w83627_saved_usable(&saved));
	state_forget(3);

	/* Capture a PWM automatic baseline, switch to DC, then restore it. */
	registers[0][0x12] = 0xa4;
	registers[0][0x11] = 170;
	cmd_mode(3, "dc");
	assert(registers[0][0x12] == 0xa1 && registers[0][0x11] == 255);
	cmd_duty(3, 50);
	assert(registers[0][0x11] == 131);
	cmd_release(3);
	assert(registers[0][0x12] == 0xa4 && registers[0][0x11] == 170);
	assert(!state_load(3, &w836).valid);

	/* A DC channel already in manual mode returns to its starting duty. */
	registers[0][0x12] = 0xa1;
	registers[0][0x11] = 230;
	cmd_duty(3, 100);
	assert(registers[0][0x11] == 254);
	cmd_duty(3, 50);
	assert(registers[0][0x11] == 130);
	cmd_release(3);
	assert(registers[0][0x12] == 0xa1 && registers[0][0x11] == 230);

	/* Partial PWM is deferred; refuse before saving or writing anything. */
	registers[0][0x12] = 0xa4;
	registers[0][0x11] = 255;
	for (unsigned pct = 50; pct <= 99; pct += 49) {
		assert(pipe(pipefd) == 0);
		fflush(stdout);
		child = fork();
		assert(child >= 0);
		if (child == 0) {
			close(pipefd[0]);
			assert(dup2(pipefd[1], STDOUT_FILENO) >= 0);
			close(pipefd[1]);
			cmd_duty(3, pct);
			_exit(0);
		}
		close(pipefd[1]);
		bytes = read(pipefd[0], output, sizeof(output) - 1);
		assert(bytes > 0);
		output[bytes] = '\0';
		close(pipefd[0]);
		assert(waitpid(child, &status, 0) == child);
		assert(WIFEXITED(status) && WEXITSTATUS(status) == EX_POLICY_);
		assert(strstr(output, "PWM below 100% is not supported") != NULL);
		assert(!state_load(3, &w836).valid);
	}
	cmd_duty(3, 100);
	cmd_release(3);
	assert(registers[0][0x12] == 0xa4 && registers[0][0x11] == 255);

	/* Channel 1 shares its control register with channel 2. */
	registers[0][0x04] = 0xf2;
	registers[0][0x01] = 255;
	cmd_mode(1, "dc");
	assert(registers[0][0x04] == 0xf3);
	cmd_release(1);
	assert(registers[0][0x04] == 0xf2);

	/* A delayed update is verified after the wait, including EINTR. */
	registers[0][0x62] = 0x40;
	registers[0][0x61] = 0x6e;
	delay_duty_writes = 1;
	sleep_interrupt = 1;
	sleep_calls = 0;
	w83627_write_duty_verify(&w836, 4, 0xfe, 1);
	assert(sleep_calls == 2 && registers[0][0x61] == 0xfe);
	delay_duty_writes = 0;

	/* A failed wait cannot be mistaken for successful verification. */
	sleep_failure = 1;
	assert(pipe(pipefd) == 0);
	fflush(stdout);
	child = fork();
	assert(child >= 0);
	if (child == 0) {
		close(pipefd[0]);
		assert(dup2(pipefd[1], STDOUT_FILENO) >= 0);
		close(pipefd[1]);
		w83627_write_duty_verify(&w836, 4, 0xfe, 1);
		_exit(0);
	}
	close(pipefd[1]);
	bytes = read(pipefd[0], output, sizeof(output) - 1);
	assert(bytes > 0);
	output[bytes] = '\0';
	close(pipefd[0]);
	assert(waitpid(child, &status, 0) == child);
	assert(WIFEXITED(status) && WEXITSTATUS(status) == EX_INTERNAL_);
	assert(strstr(output, "cannot wait for duty readback") != NULL);
	sleep_failure = 0;

	/* A real mismatch remains an error and reports the control mode. */
	registers[0][0x62] = 0x40;
	registers[0][0x61] = 0x6e;
	ignore_duty_writes = 1;
	force_automatic = 1;
	assert(pipe(pipefd) == 0);
	fflush(stdout);
	child = fork();
	assert(child >= 0);
	if (child == 0) {
		close(pipefd[0]);
		assert(dup2(pipefd[1], STDOUT_FILENO) >= 0);
		close(pipefd[1]);
		w83627_write_duty_verify(&w836, 4, 0xfe, 1);
		_exit(0);
	}
	close(pipefd[1]);
	bytes = read(pipefd[0], output, sizeof(output) - 1);
	assert(bytes > 0);
	output[bytes] = '\0';
	close(pipefd[0]);
	assert(waitpid(child, &status, 0) == child);
	assert(WIFEXITED(status) && WEXITSTATUS(status) == EX_READBACK_);
	assert(strstr(output, "read back 0x6e") != NULL);
	assert(strstr(output, "control register 0x062 is 0x50 (mode 1, dc)") != NULL);
	ignore_duty_writes = 0;
	force_automatic = 0;
	cmd_status();
	assert(unlink(test_lock_path) == 0);
	assert(rmdir(test_state_dir) == 0);
	puts("W83627 mode, tachometer, and state tests passed");
	return (0);
}
