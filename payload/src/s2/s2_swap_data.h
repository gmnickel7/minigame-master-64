/* Tables for s2_swap.c: one entry per game.  Original data for this project;
 * docs/findings/rare_more.md says where each number comes from. */

/* Gutsy Golbat: Crobat for Golbat. */
static const u8 golbat_frames0[] = {
    0x8A, 0x8A, 0x8A, 0x89, 36, 0x8C, 0xE4, 0x9A, 30, 0xB9,
};
static const u8 golbat_map0[] = {
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
};

/* Barrier Ball: Wobbuffet for Mr. Mime. */
static const u8 barrier_frames0[] = {
    0x9E,
    11,
};
static const u8 barrier_map0[] = {
    0, 0, 0, 0, 0, 0,
};
static const u8 barrier_frames1[] = {
    0xC6,
    39,
    0xE3,
    0xC6,
};
static const u8 barrier_map1[] = {
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
};

/* Tumbling Togepi: Celebi for Togepi. */
static const u8 togepi_frames0[] = {
    0x9E, 0xA3, 27, 59, 15, 0x99, 0xB2, 11, 30,
};
static const u8 togepi_map0[] = {
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
};

/* Egg Emergency: Blissey for Chansey. */
static const u8 egg_frames0[] = {
    0x98, 0x90, 0x90, 0x90, 8, 8, 8, 8, 8, 8, 10, 10, 10, 20, 72, 97,
};
static const u8 egg_map0[] = {
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
};

/* Eager Eevee: Umbreon or Espeon for Eevee. */
static const u8 eevee_frames0[] = {
    0x9E, 10, 0x98, 23, 10, 0x87, 44, 0xB2, 43, 44, 63, 0x94, 30, 60, 0x94,
};
static const u8 eevee_map0[] = {
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
};
static const u8 eevee_frames1[] = {
    0x9E, 10, 0x98, 23, 10, 0x87, 44, 0xB2, 43, 44, 63, 0x94, 30, 60, 0x94,
};
static const u8 eevee_map1[] = {
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
};

#define SWAP_GAMES 5
static const struct swap_game s2_swap_games[SWAP_GAMES] = {
    {
        0x25A670,
        0x8610AD80,
        0x00000000,
        0,
        S2_RARE_CROBAT,
        1,
        1,
        64,
        {
            {169,
             -1,
             62,
             100,
             0x0240,
             0,
             10,
             golbat_frames0,
             golbat_map0,
             0,
             {"CROBAR", "ACROBAT", "MICROBAT", "CROBATIC"}},
        },
    },
    {
        0x275E20,
        0x86307638,
        0x00000000,
        0,
        S2_RARE_WOBBUFFET,
        2,
        2,
        64,
        {
            {202,
             -1,
             60,
             100,
             0x0100,
             0,
             2,
             barrier_frames0,
             barrier_map0,
             0,
             {"WOBBLE", "BUFFET", "WOBBUFOON", "WOBBLER"}},
            {202,
             -1,
             60,
             100,
             0x0100,
             0,
             4,
             barrier_frames1,
             barrier_map1,
             0,
             {"WOBBLE", "BUFFET", "WOBBUFOON", "WOBBLER"}},
        },
    },
    {
        0x2A24E0,
        0x8670D894,
        0x00000000,
        0,
        S2_RARE_CELEBI,
        1,
        1,
        64,
        {
            {251,
             -1,
             85,
             100,
             0x0070,
             -150,
             9,
             togepi_frames0,
             togepi_map0,
             0,
             {"CELEBRITY", "CELERY", "CELEBRATE", "CELEBEE"}},
        },
    },
    {
        0x2B1540,
        0x8680856C,
        0x00000000,
        0,
        S2_RARE_BLISSEY,
        1,
        1,
        64,
        {
            {242,
             -1,
             37,
             100,
             0x01B0,
             0,
             16,
             egg_frames0,
             egg_map0,
             0,
             {"BLISSFUL", "BLISSTER", "BLIZZEY", "BLISSKIT"}},
        },
    },
    {
        0x2F2F50,
        0x86B0E0BC,
        0x00000000,
        0,
        S2_RARE_EEVEE,
        2,
        1,
        48,
        {
            {197,
             -1,
             46,
             100,
             0x00C0,
             0,
             15,
             eevee_frames0,
             eevee_map0,
             0,
             {"UMBRELLA", "UMBRAGE", "SOMBREON", "UMBRO"}},
            {196,
             -1,
             74,
             100,
             0x00C0,
             0,
             15,
             eevee_frames1,
             eevee_map1,
             0,
             {"ESPRESSO", "ESPIONAGE", "ESPECIAL", "ESPRIT"}},
        },
    },
};
