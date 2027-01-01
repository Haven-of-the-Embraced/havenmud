/* gmcp.c - Generic MUD Communication Protocol
 *
 * Implements GMCP for Mudlet mapper, web client, and QA/AI harness integration.
 * Protocol format: IAC SB GMCP "Package.Name {json}" IAC SE
 */

#if defined(macintosh)
#include <types.h>
#include <time.h>
#else
#include <sys/types.h>
#include <sys/time.h>
#include <time.h>
#endif
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "merc.h"
#include "telnet.h"

/* Direction abbreviations for the Mudlet mapper */
static const char *gmcp_dir_name[] = {
    "n", "e", "s", "w", "u", "d"
};

/*
 * Bounds-checked JSON string escaping that also strips ROM {x color codes.
 * Keeps {{ as a literal '{'.
 */
static void escape_json_n( const char *src, char *dst, size_t max_len )
{
    size_t j = 0;

    if ( !dst || max_len == 0 )
        return;
    if ( !src )
    {
        dst[0] = '\0';
        return;
    }

    while ( *src && j + 2 < max_len )
    {
        unsigned char c = (unsigned char)*src;

        /* Strip ROM color codes ({r, {x, etc.); keep {{ as literal { */
        if ( c == '{' && src[1] != '\0' )
        {
            if ( src[1] == '{' )
            {
                dst[j++] = '{';
                src += 2;
                continue;
            }
            if ( src[1] == '-' )
            {
                dst[j++] = '~';
                src += 2;
                continue;
            }
            src += 2;
            continue;
        }

        if ( c == '"' || c == '\\' )
        {
            if ( j + 3 >= max_len )
                break;
            dst[j++] = '\\';
            dst[j++] = (char)c;
            src++;
        }
        else if ( c == '\n' )
        {
            if ( j + 3 >= max_len )
                break;
            dst[j++] = '\\';
            dst[j++] = 'n';
            src++;
        }
        else if ( c == '\r' )
        {
            src++;
        }
        else if ( c == '\t' )
        {
            dst[j++] = ' ';
            src++;
        }
        else if ( c < 0x20 )
        {
            src++;
        }
        else
        {
            dst[j++] = (char)c;
            src++;
        }
    }
    dst[j] = '\0';
}

static const char *gmcp_pos_name( int pos )
{
    switch ( pos )
    {
        case POS_DEAD:      return "dead";
        case POS_MORTAL:    return "mortal";
        case POS_INCAP:     return "incap";
        case POS_STUNNED:   return "stunned";
        case POS_SLEEPING:  return "sleeping";
        case POS_RESTING:   return "resting";
        case POS_SITTING:   return "sitting";
        case POS_FIGHTING:  return "fighting";
        case POS_STANDING:  return "standing";
        default:            return "unknown";
    }
}

static bool gmcp_supports_pkg( DESCRIPTOR_DATA *d, unsigned int bit )
{
    return d && d->gmcp_enabled && ( d->gmcp_supports & bit );
}

/*
 * Send a GMCP package to a descriptor.
 * Format: IAC SB GMCP "Package.Name {json_data}" IAC SE
 */
void gmcp_send( DESCRIPTOR_DATA *d, const char *package, const char *data )
{
    char buf[MAX_STRING_LENGTH * 2];
    int len;

    if ( !d || !d->gmcp_enabled || !package )
        return;

    buf[0] = (char)IAC;
    buf[1] = (char)SB;
    buf[2] = (char)TELOPT_GMCP;

    if ( data && data[0] != '\0' )
        len = snprintf( buf + 3, sizeof(buf) - 5, "%s %s", package, data );
    else
        len = snprintf( buf + 3, sizeof(buf) - 5, "%s", package );

    if ( len < 0 )
        return;
    if ( (size_t)len >= sizeof(buf) - 5 )
        len = (int)( sizeof(buf) - 6 );

    buf[3 + len] = (char)IAC;
    buf[4 + len] = (char)SE;

    write_to_buffer( d, buf, 5 + len );
}

void gmcp_mark_dirty( CHAR_DATA *ch, unsigned int flags )
{
    if ( ch && ch->desc && ch->desc->gmcp_enabled )
        ch->desc->gmcp_dirty |= flags;
}

void gmcp_mark_room_dirty( ROOM_INDEX_DATA *room, unsigned int flags )
{
    CHAR_DATA *rch;

    if ( !room )
        return;
    for ( rch = room->people; rch != NULL; rch = rch->next_in_room )
    {
        if ( rch->desc && rch->desc->gmcp_enabled )
            rch->desc->gmcp_dirty |= flags;
    }
}

/*
 * Parse inbound Core.Supports.Set ["Room.Info", "Char.Status", ...]
 * Optional package filtering; default stays GMCP_SUP_ALL.
 */
void gmcp_handle_input( DESCRIPTOR_DATA *d, const char *payload, int len )
{
    char buf[MAX_INPUT_LENGTH];
    unsigned int mask = 0;

    if ( !d || !d->gmcp_enabled || !payload || len <= 0 )
        return;

    if ( len >= (int)sizeof(buf) )
        len = (int)sizeof(buf) - 1;
    memcpy( buf, payload, (size_t)len );
    buf[len] = '\0';

    if ( str_prefix( "Core.Supports.Set", buf ) != 0 )
        return;
    if ( strchr( buf, '[' ) == NULL )
        return;

    if ( strstr( buf, "\"Room " ) || strstr( buf, "\"Room\"" ) )
        mask |= GMCP_SUP_ROOM | GMCP_SUP_CHARS | GMCP_SUP_ITEMS;
    if ( strstr( buf, "Room.Info" ) )
        mask |= GMCP_SUP_ROOM;
    if ( strstr( buf, "Room.Chars" ) )
        mask |= GMCP_SUP_CHARS;
    if ( strstr( buf, "Room.Items" ) )
        mask |= GMCP_SUP_ITEMS;
    if ( strstr( buf, "\"Char " ) || strstr( buf, "\"Char\"" ) )
        mask |= GMCP_SUP_VITALS | GMCP_SUP_STATUS | GMCP_SUP_ITEMS | GMCP_SUP_AFFECTS;
    if ( strstr( buf, "Char.Vitals" ) )
        mask |= GMCP_SUP_VITALS;
    if ( strstr( buf, "Char.Status" ) )
        mask |= GMCP_SUP_STATUS;
    if ( strstr( buf, "Char.Items" ) )
        mask |= GMCP_SUP_ITEMS;
    if ( strstr( buf, "Char.Affects" ) )
        mask |= GMCP_SUP_AFFECTS;
    if ( strstr( buf, "\"Comm " ) || strstr( buf, "\"Comm\"" ) || strstr( buf, "Comm.Channel" ) )
        mask |= GMCP_SUP_COMM;

    d->gmcp_supports = mask;
    d->gmcp_dirty |= GMCP_DIRTY_ROOM | GMCP_DIRTY_STATUS | GMCP_DIRTY_CHARS
                  |  GMCP_DIRTY_ITEMS | GMCP_DIRTY_ROOM_ITEMS | GMCP_DIRTY_AFFECTS;
}

/*
 * Send Room.Info — mapper packet extended with desc, flags, and doors.
 * Keeps 'exits' strictly open exits for Mudlet compatibility.
 */
void gmcp_send_room( CHAR_DATA *ch )
{
    char buf[MAX_STRING_LENGTH * 2];
    char exits_buf[512];
    char doors_buf[256];
    char flags_buf[256];
    char escaped_name[512];
    char escaped_area[256];
    char escaped_desc[1024];
    ROOM_INDEX_DATA *room;
    int i;
    bool first_exit = TRUE;
    bool first_door = TRUE;
    bool first_flag = TRUE;
    size_t pos;

    if ( !ch || !gmcp_supports_pkg( ch->desc, GMCP_SUP_ROOM ) || !ch->in_room )
        return;

    room = ch->in_room;

    /* Open exits only (Mudlet mapper compatible) */
    pos = (size_t)snprintf( exits_buf, sizeof(exits_buf), "{" );
    for ( i = 0; i < 6; i++ )
    {
        EXIT_DATA *pexit = room->exit[i];
        if ( pexit != NULL
        &&   pexit->u1.to_room != NULL
        &&   !IS_SET( pexit->exit_info, EX_CLOSED ) )
        {
            int n = snprintf( exits_buf + pos, sizeof(exits_buf) - pos,
                "%s\"%s\":%d",
                first_exit ? "" : ",",
                gmcp_dir_name[i],
                pexit->u1.to_room->vnum );
            if ( n > 0 && pos + (size_t)n < sizeof(exits_buf) )
                pos += (size_t)n;
            first_exit = FALSE;
        }
    }
    snprintf( exits_buf + pos, sizeof(exits_buf) - pos, "}" );

    /* Closed / locked doors (omit secret doors from mortals) */
    pos = (size_t)snprintf( doors_buf, sizeof(doors_buf), "{" );
    for ( i = 0; i < 6; i++ )
    {
        EXIT_DATA *pexit = room->exit[i];
        if ( pexit != NULL && IS_SET( pexit->exit_info, EX_CLOSED ) )
        {
            if ( IS_SET( pexit->exit_info, EX_HIDDEN ) && !IS_IMMORTAL( ch ) )
                continue;
            const char *state = IS_SET( pexit->exit_info, EX_LOCKED ) ? "locked" : "closed";
            int n = snprintf( doors_buf + pos, sizeof(doors_buf) - pos,
                "%s\"%s\":\"%s\"",
                first_door ? "" : ",",
                gmcp_dir_name[i],
                state );
            if ( n > 0 && pos + (size_t)n < sizeof(doors_buf) )
                pos += (size_t)n;
            first_door = FALSE;
        }
    }
    snprintf( doors_buf + pos, sizeof(doors_buf) - pos, "}" );

    /* Selected room flags */
    pos = (size_t)snprintf( flags_buf, sizeof(flags_buf), "[" );
    {
        struct { int bit; const char *name; } rflags[] = {
            { ROOM_DARK,      "dark" },
            { ROOM_NO_MOB,    "no_mob" },
            { ROOM_INDOORS,   "indoors" },
            { ROOM_PRIVATE,   "private" },
            { ROOM_SAFE,      "safe" },
            { ROOM_SOLITARY,  "solitary" },
            { ROOM_NO_RECALL, "no_recall" }
        };
        int k;
        for ( k = 0; k < (int)( sizeof(rflags) / sizeof(rflags[0]) ); k++ )
        {
            if ( IS_SET( room->room_flags, rflags[k].bit ) )
            {
                int n = snprintf( flags_buf + pos, sizeof(flags_buf) - pos,
                    "%s\"%s\"", first_flag ? "" : ",", rflags[k].name );
                if ( n > 0 && pos + (size_t)n < sizeof(flags_buf) )
                    pos += (size_t)n;
                first_flag = FALSE;
            }
        }
    }
    snprintf( flags_buf + pos, sizeof(flags_buf) - pos, "]" );

    escape_json_n( room->name ? room->name : "Unknown", escaped_name, sizeof(escaped_name) );
    escape_json_n( (room->area && room->area->name) ? room->area->name : "Unknown",
        escaped_area, sizeof(escaped_area) );
    escape_json_n( room->description ? room->description : "", escaped_desc, sizeof(escaped_desc) );

    snprintf( buf, sizeof(buf),
        "{\"num\":%d,"
         "\"name\":\"%s\","
         "\"area\":\"%s\","
         "\"environment\":\"%s\","
         "\"desc\":\"%s\","
         "\"flags\":%s,"
         "\"exits\":%s,"
         "\"doors\":%s}",
        room->vnum,
        escaped_name,
        escaped_area,
        sector_name( room->sector_type ),
        escaped_desc,
        flags_buf,
        exits_buf,
        doors_buf );

    gmcp_send( ch->desc, "Room.Info", buf );
}

/*
 * Send Char.Vitals — health, mana, movement, and World of Darkness stats.
 */
void gmcp_send_char_vitals( CHAR_DATA *ch )
{
    char buf[MAX_STRING_LENGTH];
    int willpower = 0;
    int max_willpower = 0;
    int bloodpool = 0;
    int max_bloodpool = 0;
    int rage = 0;
    int max_rage = 0;
    int gnosis = 0;
    int max_gnosis = 0;
    int quintessence = 0;
    int max_quintessence = 0;
    int paradox = 0;

    if ( !ch || !gmcp_supports_pkg( ch->desc, GMCP_SUP_VITALS ) || IS_NPC(ch) )
        return;

    willpower = ch->cswillpower;
    max_willpower = ch->csmax_willpower;

    if ( ch->pcdata )
    {
        rage = ch->pcdata->rage[0];
        max_rage = ch->pcdata->rage[1];
        gnosis = ch->pcdata->gnosis[0];
        max_gnosis = ch->pcdata->gnosis[1];
    }

    bloodpool = ch->pblood / 10;
    max_bloodpool = ch->max_pblood / 10;
    quintessence = ch->quintessence;
    max_quintessence = ch->max_quintessence;
    paradox = ch->paradox;

    snprintf( buf, sizeof(buf),
        "{\"hp\":%d,\"maxhp\":%d,"
         "\"mana\":%d,\"maxmana\":%d,"
         "\"move\":%d,\"maxmove\":%d,"
         "\"willpower\":%d,\"maxwillpower\":%d,"
         "\"bloodpool\":%d,\"maxbloodpool\":%d,"
         "\"rage\":%d,\"maxrage\":%d,"
         "\"gnosis\":%d,\"maxgnosis\":%d,"
         "\"quintessence\":%d,\"maxquintessence\":%d,"
         "\"paradox\":%d}",
        ch->hit, ch->max_hit,
        ch->mana, ch->max_mana,
        ch->move, ch->max_move,
        willpower, max_willpower,
        bloodpool, max_bloodpool,
        rage, max_rage,
        gnosis, max_gnosis,
        quintessence, max_quintessence,
        paradox );

    gmcp_send( ch->desc, "Char.Vitals", buf );
}

/*
 * Send Char.Status — identity, position, fighting target, currency, exp.
 */
void gmcp_send_char_status( CHAR_DATA *ch )
{
    char buf[MAX_STRING_LENGTH];
    char name_esc[128];
    char race_esc[128];
    char clan_esc[128];
    char fight_esc[128];
    int target_pct = -1;

    if ( !ch || !gmcp_supports_pkg( ch->desc, GMCP_SUP_STATUS ) || IS_NPC( ch ) )
        return;

    escape_json_n( ch->name ? ch->name : "", name_esc, sizeof(name_esc) );
    escape_json_n( race_table[ch->race].name ? race_table[ch->race].name : "unknown",
        race_esc, sizeof(race_esc) );
    escape_json_n( clan_table[ch->clan].name ? clan_table[ch->clan].name : "",
        clan_esc, sizeof(clan_esc) );

    if ( ch->fighting && can_see( ch, ch->fighting ) )
    {
        const char *fn = IS_NPC( ch->fighting ) ? ch->fighting->short_descr : ch->fighting->name;
        escape_json_n( fn ? fn : "", fight_esc, sizeof(fight_esc) );
        if ( ch->fighting->max_hit > 0 )
            target_pct = ( ch->fighting->hit * 100 ) / ch->fighting->max_hit;
    }
    else
    {
        fight_esc[0] = '\0';
    }

    snprintf( buf, sizeof(buf),
        "{\"name\":\"%s\","
         "\"level\":%d,"
         "\"race\":\"%s\","
         "\"clan\":\"%s\","
         "\"position\":\"%s\","
         "\"fighting\":\"%s\","
         "\"target_hp_pct\":%d,"
         "\"gold\":%ld,"
         "\"exp\":%d,"
         "\"questpoints\":%d}",
        name_esc,
        ch->level,
        race_esc,
        clan_esc,
        gmcp_pos_name( ch->position ),
        fight_esc,
        target_pct,
        ch->gold,
        ch->exp,
        ch->qpoints );

    gmcp_send( ch->desc, "Char.Status", buf );
}

/*
 * Send Room.Chars — visible characters in ch->in_room (excluding self).
 * Strict can_see(); vnum included for IMMs only.
 */
void gmcp_send_room_chars( CHAR_DATA *ch )
{
    char buf[MAX_STRING_LENGTH * 2];
    CHAR_DATA *rch;
    size_t pos;
    int count = 0;

    if ( !ch || !gmcp_supports_pkg( ch->desc, GMCP_SUP_CHARS ) || !ch->in_room )
        return;

    pos = (size_t)snprintf( buf, sizeof(buf), "[" );
    for ( rch = ch->in_room->people; rch != NULL && count < 40; rch = rch->next_in_room )
    {
        char name_esc[128];
        char short_esc[256];
        char fight_esc[128];
        int n;

        if ( rch == ch || !can_see( ch, rch ) )
            continue;

        escape_json_n( rch->name ? rch->name : "", name_esc, sizeof(name_esc) );
        escape_json_n( IS_NPC( rch ) ? ( rch->short_descr ? rch->short_descr : rch->name )
                                     : ( rch->name ? rch->name : "" ),
                       short_esc, sizeof(short_esc) );
        if ( rch->fighting && can_see( ch, rch->fighting ) )
            escape_json_n( IS_NPC( rch->fighting ) ? rch->fighting->short_descr : rch->fighting->name,
                fight_esc, sizeof(fight_esc) );
        else
            fight_esc[0] = '\0';

        if ( IS_IMMORTAL( ch ) && IS_NPC( rch ) && rch->pIndexData )
        {
            n = snprintf( buf + pos, sizeof(buf) - pos,
                "%s{\"name\":\"%s\",\"short\":\"%s\",\"type\":\"npc\",\"position\":\"%s\",\"fighting\":\"%s\",\"vnum\":%d}",
                count > 0 ? "," : "", name_esc, short_esc,
                gmcp_pos_name( rch->position ), fight_esc, rch->pIndexData->vnum );
        }
        else
        {
            n = snprintf( buf + pos, sizeof(buf) - pos,
                "%s{\"name\":\"%s\",\"short\":\"%s\",\"type\":\"%s\",\"position\":\"%s\",\"fighting\":\"%s\"}",
                count > 0 ? "," : "", name_esc, short_esc,
                IS_NPC( rch ) ? "npc" : "pc",
                gmcp_pos_name( rch->position ), fight_esc );
        }

        if ( n <= 0 || pos + (size_t)n >= sizeof(buf) - 4 )
            break;
        pos += (size_t)n;
        count++;
    }
    snprintf( buf + pos, sizeof(buf) - pos, "]" );
    gmcp_send( ch->desc, "Room.Chars", buf );
}

static size_t append_obj_json( CHAR_DATA *ch, OBJ_DATA *obj, char *buf, size_t max_len, bool need_comma )
{
    char name_esc[128];
    char short_esc[256];
    const char *type_str = item_name( obj->item_type );
    int n;

    escape_json_n( obj->name ? obj->name : "", name_esc, sizeof(name_esc) );
    escape_json_n( obj->short_descr ? obj->short_descr : "", short_esc, sizeof(short_esc) );

    if ( IS_IMMORTAL( ch ) && obj->pIndexData )
    {
        n = snprintf( buf, max_len,
            "%s{\"name\":\"%s\",\"short\":\"%s\",\"type\":\"%s\",\"wear_loc\":%d,\"vnum\":%d}",
            need_comma ? "," : "", name_esc, short_esc,
            type_str ? type_str : "unknown", obj->wear_loc, obj->pIndexData->vnum );
    }
    else
    {
        n = snprintf( buf, max_len,
            "%s{\"name\":\"%s\",\"short\":\"%s\",\"type\":\"%s\",\"wear_loc\":%d}",
            need_comma ? "," : "", name_esc, short_esc,
            type_str ? type_str : "unknown", obj->wear_loc );
    }
    if ( n <= 0 || (size_t)n >= max_len )
        return 0;
    return (size_t)n;
}

/*
 * Send Char.Items — inventory and equipped objects (capped at 60 total).
 */
void gmcp_send_char_items( CHAR_DATA *ch )
{
    char buf[MAX_STRING_LENGTH * 2];
    OBJ_DATA *obj;
    size_t pos;
    int inv_count = 0;
    int eq_count = 0;

    if ( !ch || !gmcp_supports_pkg( ch->desc, GMCP_SUP_ITEMS ) || IS_NPC( ch ) )
        return;

    pos = (size_t)snprintf( buf, sizeof(buf), "{\"inv\":[" );
    for ( obj = ch->carrying; obj != NULL && inv_count < 40; obj = obj->next_content )
    {
        size_t added;
        if ( obj->wear_loc != WEAR_NONE || !can_see_obj( ch, obj ) )
            continue;
        added = append_obj_json( ch, obj, buf + pos, sizeof(buf) - pos - 32, inv_count > 0 );
        if ( added == 0 )
            break;
        pos += added;
        inv_count++;
    }
    pos += (size_t)snprintf( buf + pos, sizeof(buf) - pos, "],\"eq\":[" );
    for ( obj = ch->carrying; obj != NULL && eq_count < 25; obj = obj->next_content )
    {
        size_t added;
        if ( obj->wear_loc == WEAR_NONE || !can_see_obj( ch, obj ) )
            continue;
        added = append_obj_json( ch, obj, buf + pos, sizeof(buf) - pos - 8, eq_count > 0 );
        if ( added == 0 )
            break;
        pos += added;
        eq_count++;
    }
    snprintf( buf + pos, sizeof(buf) - pos, "]}" );
    gmcp_send( ch->desc, "Char.Items", buf );
}

/*
 * Send Room.Items — visible objects on the floor (capped at 50).
 */
void gmcp_send_room_items( CHAR_DATA *ch )
{
    char buf[MAX_STRING_LENGTH * 2];
    OBJ_DATA *obj;
    size_t pos;
    int count = 0;

    if ( !ch || !gmcp_supports_pkg( ch->desc, GMCP_SUP_ITEMS ) || !ch->in_room )
        return;

    pos = (size_t)snprintf( buf, sizeof(buf), "[" );
    for ( obj = ch->in_room->contents; obj != NULL && count < 50; obj = obj->next_content )
    {
        size_t added;
        if ( !can_see_obj( ch, obj ) )
            continue;
        added = append_obj_json( ch, obj, buf + pos, sizeof(buf) - pos - 4, count > 0 );
        if ( added == 0 )
            break;
        pos += added;
        count++;
    }
    snprintf( buf + pos, sizeof(buf) - pos, "]" );
    gmcp_send( ch->desc, "Room.Items", buf );
}

/*
 * Send Char.Affects — active affects (capped at 40).
 */
void gmcp_send_char_affects( CHAR_DATA *ch )
{
    char buf[MAX_STRING_LENGTH * 2];
    AFFECT_DATA *paf;
    size_t pos;
    int count = 0;

    if ( !ch || !gmcp_supports_pkg( ch->desc, GMCP_SUP_AFFECTS ) || IS_NPC( ch ) )
        return;

    pos = (size_t)snprintf( buf, sizeof(buf), "[" );
    for ( paf = ch->affected; paf != NULL && count < 40; paf = paf->next )
    {
        char name_esc[128];
        const char *sname = ( paf->type >= 0 && paf->type < MAX_SKILL ) ? skill_table[paf->type].name : "affect";
        int n;

        escape_json_n( sname ? sname : "affect", name_esc, sizeof(name_esc) );
        n = snprintf( buf + pos, sizeof(buf) - pos,
            "%s{\"name\":\"%s\",\"duration\":%d,\"location\":%d,\"modifier\":%d}",
            count > 0 ? "," : "", name_esc, paf->duration, paf->location, paf->modifier );
        if ( n <= 0 || pos + (size_t)n >= sizeof(buf) - 4 )
            break;
        pos += (size_t)n;
        count++;
    }
    snprintf( buf + pos, sizeof(buf) - pos, "]" );
    gmcp_send( ch->desc, "Char.Affects", buf );
}

/*
 * Send Comm.Channel — immediate structured chat/emote packet.
 */
void gmcp_send_comm( CHAR_DATA *ch, const char *channel, const char *talker, const char *text )
{
    char buf[MAX_STRING_LENGTH * 2];
    char chan_esc[64];
    char talker_esc[128];
    char text_esc[1024];

    if ( !ch || !gmcp_supports_pkg( ch->desc, GMCP_SUP_COMM ) )
        return;

    escape_json_n( channel ? channel : "", chan_esc, sizeof(chan_esc) );
    escape_json_n( talker ? talker : "", talker_esc, sizeof(talker_esc) );
    escape_json_n( text ? text : "", text_esc, sizeof(text_esc) );

    snprintf( buf, sizeof(buf),
        "{\"channel\":\"%s\",\"talker\":\"%s\",\"text\":\"%s\"}",
        chan_esc, talker_esc, text_esc );

    gmcp_send( ch->desc, "Comm.Channel", buf );
}

/*
 * Flush all dirty GMCP snapshots for a single descriptor.
 */
void gmcp_flush( DESCRIPTOR_DATA *d )
{
    CHAR_DATA *ch;
    unsigned int dirty;

    if ( !d || !d->gmcp_enabled || d->gmcp_dirty == 0 )
        return;

    ch = d->character;
    if ( !ch || d->connected != CON_PLAYING )
    {
        d->gmcp_dirty = 0;
        return;
    }

    dirty = d->gmcp_dirty;
    d->gmcp_dirty = 0;

    if ( dirty & GMCP_DIRTY_ROOM )
        gmcp_send_room( ch );
    if ( dirty & GMCP_DIRTY_STATUS )
        gmcp_send_char_status( ch );
    if ( dirty & GMCP_DIRTY_CHARS )
        gmcp_send_room_chars( ch );
    if ( dirty & GMCP_DIRTY_ITEMS )
        gmcp_send_char_items( ch );
    if ( dirty & GMCP_DIRTY_ROOM_ITEMS )
        gmcp_send_room_items( ch );
    if ( dirty & GMCP_DIRTY_AFFECTS )
        gmcp_send_char_affects( ch );
}

void gmcp_flush_all( void )
{
    DESCRIPTOR_DATA *d;

    for ( d = descriptor_list; d != NULL; d = d->next )
    {
        if ( d->gmcp_enabled && d->gmcp_dirty != 0 )
            gmcp_flush( d );
    }
}

/*
 * Helper: sector type to environment name string for mapper coloring.
 */
const char *sector_name( int sector )
{
    switch ( sector )
    {
        case SECT_INSIDE:       return "indoors";
        case SECT_CITY:         return "city";
        case SECT_FIELD:        return "field";
        case SECT_FOREST:       return "forest";
        case SECT_HILLS:        return "hills";
        case SECT_MOUNTAIN:     return "mountain";
        case SECT_WATER_SWIM:   return "shallowwater";
        case SECT_WATER_NOSWIM: return "water";
        case SECT_AIR:          return "air";
        case SECT_DESERT:       return "desert";
        case SECT_WATER_DROWN:  return "underwater";
        case SECT_HOT:          return "lava";
        case SECT_COLD:         return "tundra";
        case SECT_NODE:         return "node";
        default:                return "unknown";
    }
}
