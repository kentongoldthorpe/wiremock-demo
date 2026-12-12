/*
 * pocket-term - terminal chat client for the escape-room pocket device.
 *
 * Two threads:
 *   - the UI thread owns ncurses: it draws and reads the keyboard
 *   - the link thread owns the network: it sends queued messages and polls
 *     the hub, so a slow or dead hub never freezes the screen
 * Everything they share lives in `S`, guarded by S.lock.
 */
#include <locale.h>
#include <ncurses.h>
#include <pthread.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "hub.h"

#define LOG_MAX    200 /* messages kept in memory */
#define OUTBOX_MAX 8
#define TEXT_MAX   200 /* longest message a player can type */

#define POLL_EVERY_MS   1000
#define STATUS_EVERY_MS 5000
#define TICK_MS         100

enum { FROM_OTHER, FROM_ME, FROM_SYSTEM };

typedef struct {
    int  kind;
    char from[32];
    char text[256];
} line_t;

static struct {
    pthread_mutex_t lock;
    line_t log[LOG_MAX];
    int    log_len;
    char   outbox[OUTBOX_MAX][TEXT_MAX + 1];
    int    outbox_len;
    bool   online;
    char   room[32];
    int    players;
    bool   dirty; /* something changed, UI should redraw */
} S = { .lock = PTHREAD_MUTEX_INITIALIZER, .room = "?" };

static hub_t hub = { .base_url = "http://localhost:8080", .handle = "ghost", .timeout_ms = 2000 };
static volatile sig_atomic_t quit;

/* ---- shared state helpers (call with S.lock held) ---- */

static void log_add(int kind, const char *from, const char *text)
{
    if (S.log_len == LOG_MAX) {
        memmove(&S.log[0], &S.log[1], sizeof(line_t) * (LOG_MAX - 1));
        S.log_len--;
    }
    line_t *l = &S.log[S.log_len++];
    l->kind = kind;
    snprintf(l->from, sizeof l->from, "%s", from);
    snprintf(l->text, sizeof l->text, "%s", text);
    S.dirty = true;
}

static void set_online(bool online)
{
    if (S.online != online) {
        S.online = online;
        log_add(FROM_SYSTEM, "", online ? "link established" : "LINK LOST - retrying...");
    }
}

/* ---- link thread ---- */

static void *link_main(void *arg)
{
    (void)arg;
    long since = 0;
    int poll_in = 0, status_in = 0;
    hub_msg_t batch[16];

    while (!quit) {
        /* 1. send whatever the player typed */
        char text[TEXT_MAX + 1];
        bool have = false;
        pthread_mutex_lock(&S.lock);
        if (S.outbox_len > 0) {
            memcpy(text, S.outbox[0], sizeof text);
            memmove(S.outbox[0], S.outbox[1], sizeof S.outbox[0] * (OUTBOX_MAX - 1));
            S.outbox_len--;
            have = true;
        }
        pthread_mutex_unlock(&S.lock);

        if (have) {
            hub_rc rc = hub_send(&hub, text, NULL);
            pthread_mutex_lock(&S.lock);
            if (rc == HUB_OK) {
                log_add(FROM_ME, hub.handle, text);
            } else {
                char why[300];
                snprintf(why, sizeof why, "not sent (%s): %s", hub_strerror(rc), text);
                log_add(FROM_SYSTEM, "", why);
            }
            pthread_mutex_unlock(&S.lock);
            continue; /* drain the outbox before polling */
        }

        /* 2. poll for new messages */
        if (poll_in <= 0) {
            int n = 0;
            hub_rc rc = hub_fetch(&hub, since, batch, 16, &n);
            pthread_mutex_lock(&S.lock);
            set_online(rc == HUB_OK);
            for (int i = 0; i < n; i++) {
                if (batch[i].id > since)
                    since = batch[i].id;
                /* our own messages were already shown when we sent them */
                if (strcmp(batch[i].from, hub.handle) != 0)
                    log_add(FROM_OTHER, batch[i].from, batch[i].text);
            }
            pthread_mutex_unlock(&S.lock);
            poll_in = POLL_EVERY_MS;
        }

        /* 3. refresh room info now and then */
        if (status_in <= 0) {
            hub_status_t st;
            if (hub_status(&hub, &st) == HUB_OK) {
                pthread_mutex_lock(&S.lock);
                snprintf(S.room, sizeof S.room, "%s", st.room);
                S.players = st.players;
                S.dirty = true;
                pthread_mutex_unlock(&S.lock);
            }
            status_in = STATUS_EVERY_MS;
        }

        usleep(TICK_MS * 1000);
        poll_in -= TICK_MS;
        status_in -= TICK_MS;
    }
    return NULL;
}

/* ---- UI thread ---- */

enum { C_NORMAL = 1, C_BAR, C_ME, C_SYSTEM, C_ALERT };

static WINDOW *w_bar, *w_log, *w_input;

static void layout(void)
{
    if (w_bar)   delwin(w_bar);
    if (w_log)   delwin(w_log);
    if (w_input) delwin(w_input);
    int log_rows = LINES - 2 > 1 ? LINES - 2 : 1;
    w_bar   = newwin(1, COLS, 0, 0);
    w_log   = newwin(log_rows, COLS, 1, 0);
    w_input = newwin(1, COLS, LINES - 1, 0);
    scrollok(w_log, TRUE);
    keypad(w_input, TRUE);
    wtimeout(w_input, TICK_MS); /* wgetch gives up after a tick so we can redraw */
    wbkgd(w_bar, COLOR_PAIR(C_BAR));
    wbkgd(w_log, COLOR_PAIR(C_NORMAL));
    wbkgd(w_input, COLOR_PAIR(C_NORMAL));
}

static void draw(const char *input)
{
    pthread_mutex_lock(&S.lock);

    werase(w_bar);
    mvwprintw(w_bar, 0, 0, " %s@%s", hub.handle, S.room);
    char right[48];
    snprintf(right, sizeof right, "%d online  %s ", S.players, S.online ? "LINK OK" : "NO LINK");
    if (!S.online)
        wattron(w_bar, COLOR_PAIR(C_ALERT) | A_BOLD);
    mvwprintw(w_bar, 0, COLS - (int)strlen(right) > 0 ? COLS - (int)strlen(right) : 0, "%s", right);
    wattroff(w_bar, COLOR_PAIR(C_ALERT) | A_BOLD);

    /* Reprint the whole log into a scrolling window: the tail stays visible
     * and line wrapping comes for free. 200 lines is nothing, even on a Pi. */
    werase(w_log);
    wmove(w_log, 0, 0);
    for (int i = 0; i < S.log_len; i++) {
        const line_t *l = &S.log[i];
        if (getcurx(w_log) != 0) /* a line that exactly fills the width already wrapped */
            waddch(w_log, '\n');
        if (l->kind == FROM_SYSTEM) {
            wattron(w_log, COLOR_PAIR(C_SYSTEM));
            wprintw(w_log, "* %s", l->text);
            wattroff(w_log, COLOR_PAIR(C_SYSTEM));
        } else {
            int attr = l->kind == FROM_ME ? COLOR_PAIR(C_ME) : A_BOLD;
            wattron(w_log, attr);
            wprintw(w_log, "<%s>", l->from);
            wattroff(w_log, attr);
            wprintw(w_log, " %s", l->text);
        }
    }
    S.dirty = false;
    pthread_mutex_unlock(&S.lock);

    /* Show the tail of the input if it is wider than the screen. */
    int room = COLS - 3 > 1 ? COLS - 3 : 1;
    int len = (int)strlen(input);
    werase(w_input);
    mvwprintw(w_input, 0, 0, "> %s", input + (len > room ? len - room : 0));

    wnoutrefresh(w_bar);
    wnoutrefresh(w_log);
    wnoutrefresh(w_input);
    doupdate();
}

static void submit(const char *text)
{
    if (strcmp(text, "/quit") == 0) {
        quit = 1;
        return;
    }
    pthread_mutex_lock(&S.lock);
    if (S.outbox_len < OUTBOX_MAX)
        snprintf(S.outbox[S.outbox_len++], sizeof S.outbox[0], "%s", text);
    else
        log_add(FROM_SYSTEM, "", "outbox full - wait for the link");
    pthread_mutex_unlock(&S.lock);
}

static void on_sigint(int sig) { (void)sig; quit = 1; }

static void usage(const char *prog)
{
    fprintf(stderr,
            "usage: %s [-u hub_url] [-n handle]\n"
            "  -u  hub base URL   (default $POCKET_HUB or http://localhost:8080)\n"
            "  -n  player handle  (default $POCKET_HANDLE or ghost)\n"
            "Type a message and press Enter. /quit or Ctrl-C exits.\n",
            prog);
}

int main(int argc, char **argv)
{
    const char *env;
    if ((env = getenv("POCKET_HUB")))
        snprintf(hub.base_url, sizeof hub.base_url, "%s", env);
    if ((env = getenv("POCKET_HANDLE")))
        snprintf(hub.handle, sizeof hub.handle, "%s", env);

    int opt;
    while ((opt = getopt(argc, argv, "u:n:h")) != -1) {
        switch (opt) {
        case 'u': snprintf(hub.base_url, sizeof hub.base_url, "%s", optarg); break;
        case 'n': snprintf(hub.handle, sizeof hub.handle, "%s", optarg); break;
        default:  usage(argv[0]); return opt == 'h' ? 0 : 2;
        }
    }

    setlocale(LC_ALL, "");
    signal(SIGINT, on_sigint);
    hub_global_init();

    initscr();
    cbreak();
    noecho();
    if (has_colors()) {
        start_color();
        init_pair(C_NORMAL, COLOR_GREEN, COLOR_BLACK);
        init_pair(C_BAR,    COLOR_BLACK, COLOR_GREEN);
        init_pair(C_ME,     COLOR_CYAN,  COLOR_BLACK);
        init_pair(C_SYSTEM, COLOR_YELLOW, COLOR_BLACK);
        init_pair(C_ALERT,  COLOR_WHITE, COLOR_RED);
    }
    layout();

    pthread_mutex_lock(&S.lock);
    log_add(FROM_SYSTEM, "", "pocket-term booting... dialing hub");
    pthread_mutex_unlock(&S.lock);

    pthread_t link;
    pthread_create(&link, NULL, link_main, NULL);

    char input[TEXT_MAX + 1] = "";
    int len = 0;
    bool redraw = true;

    while (!quit) {
        pthread_mutex_lock(&S.lock);
        redraw = redraw || S.dirty;
        pthread_mutex_unlock(&S.lock);
        if (redraw)
            draw(input);
        redraw = true;

        int ch = wgetch(w_input);
        if (ch == ERR) {
            redraw = false; /* just a tick, nothing typed */
        } else if (ch == KEY_RESIZE) {
            layout();
        } else if (ch == '\n' || ch == '\r' || ch == KEY_ENTER) {
            if (len > 0)
                submit(input);
            input[len = 0] = '\0';
        } else if (ch == KEY_BACKSPACE || ch == 127 || ch == 8) {
            /* drop one whole UTF-8 character, not just one byte */
            while (len > 0 && ((unsigned char)input[len - 1] & 0xC0) == 0x80)
                len--;
            if (len > 0)
                len--;
            input[len] = '\0';
        } else if (ch >= 32 && ch < 256 && len < TEXT_MAX) {
            input[len++] = (char)ch;
            input[len] = '\0';
        }
    }

    endwin();
    pthread_join(link, NULL);
    hub_global_cleanup();
    return 0;
}
