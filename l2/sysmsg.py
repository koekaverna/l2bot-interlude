"""System message codes (Mobius SystemMessageId, @ClientString id) by name.

Logic compares SystemMsg.msg_id against these names, not against bare numbers. The *_FAIL
tables turn a failure code into a short reason for the log.
"""

# --- experience ----------------------------------------------------------------------------
SM_EARNED_EXP = 45
SM_EARNED_EXP_SP = 95

# --- pickup, cast, books (replies the body waits for) -----------------------------------------
SM_PICKUP_FAIL = (55, 56, 57, 129, 370)  # someone else's loot, full inventory, etc.: pickup did not happen
SM_TARGET_NOT_SEEN = 181  # Cannot see target
SM_NOT_ENOUGH_MP = 24
SM_WRONG_TARGET = 109
SM_CAST_FAIL = (SM_TARGET_NOT_SEEN, SM_NOT_ENOUGH_MP, SM_WRONG_TARGET)
SM_NO_SPELLBOOK = 276  # no book/materials to learn the skill

# --- clan ------------------------------------------------------------------------------------
# SystemMessages related to the clan (ids from SystemMessageId.java, @ClientString).
SM_CLAN_CREATED = 189  # Your clan has been created.
SM_CLAN_ENTERED = 195  # Entered the clan.
SM_CLAN_MEMBER_JOINED = 222  # $s1 has joined the clan.
SM_CLAN_CREATE_FAIL = {
    188: "no_name",  # Please create your clan name.
    190: "already_in_clan",  # You have failed to create a clan.
    229: "level_below_10",  # You do not meet the criteria ir order to create a clan.
    230: "create_penalty_10_days",  # You must wait 10 days before creating a new clan.
    261: "name_invalid",
    262: "name_length",
    5: "name_taken",  # $s1 already exists.
}
# Replies to the inviter on RequestJoinPledge / RequestAnswerJoinPledge.
SM_CLAN_INVITE_FAIL = {
    4: "self",  # You cannot ask yourself to apply to a clan.
    10: "in_other_clan",  # $s1 is working with another clan.
    152: "wrong_target",  # You have invited the wrong target (offline).
    153: "target_busy",  # $s1 is busy. Please try again later.
    164: "waiting_other_reply",  # we ourselves have another request open
    224: "declined",  # $s1 did not respond: Invitation to the clan has been cancelled.
    196: "declined",  # $s1 declined your clan invitation.
    308: "declined",  # The player declined your clan invitation.
    231: "clan_dismiss_penalty",  # the clan dismissed someone: a day of no admissions
    760: "join_penalty",  # $s1 cannot join: one day has not yet passed since he/she left another clan.
    794: "no_rights",  # You are not authorized to do that.
    1835: "clan_full",  # $s1 is full and cannot accept additional clan members at this time.
}

# --- trade ------------------------------------------------------------------------------------
# SystemMessageId (ClientString id) — trade replies.
SM_OUT_OF_RANGE = 22
SM_TRADE_REQUESTED = 118  # You have requested a trade with $s1.
SM_TRADE_DENIED = 119  # $s1 has denied your request to trade.
SM_TRADE_BEGIN = 120  # You begin trading with $s1.
SM_TRADE_CONFIRMED = 121  # $s1 has confirmed the trade.
SM_TRADE_OK = 123  # Your trade is successful.
SM_TRADE_CANCELED = 124  # $s1 has canceled the trade.
SM_ALREADY_TRADING = 142  # You are already trading with someone.
SM_PARTNER_BUSY = 143  # $s1 is already trading with another person.
SM_NOT_ONLINE = 145
TRADE_FAIL = {SM_OUT_OF_RANGE: "out_of_range", SM_TRADE_DENIED: "denied", SM_ALREADY_TRADING: "already_trading",
              SM_PARTNER_BUSY: "partner_busy", SM_NOT_ONLINE: "not_online", SM_TRADE_CANCELED: "canceled"}

# --- warehouse -------------------------------------------------------------------------------
# SystemMessageId (ClientString id) — warehouse-keeper replies.
SM_NOT_ENOUGH_ADENA = 279
SM_WH_EMPTY = 282  # You have not deposited any items in your warehouse (empty warehouse on WithdrawC/WithdrawP)
SM_CLAN_WH_NO_RIGHT = 709  # You do not have the right to use the clan warehouse (no clan / no right to withdraw)
SM_CLAN_WH_LEVEL = 710  # Only clans of clan level 1 or higher can use a clan warehouse
SM_TOO_FAR = 763  # You failed at sending the package because you are too far from the warehouse
SM_QUANTITY_EXCEEDED = 1036  # You have exceeded the quantity that can be inputted (warehouse full)
WAREHOUSE_FAIL = {SM_NOT_ENOUGH_ADENA: "no_adena", SM_WH_EMPTY: "empty", SM_CLAN_WH_NO_RIGHT: "no_right",
                  SM_CLAN_WH_LEVEL: "clan_level", SM_TOO_FAR: "too_far", SM_QUANTITY_EXCEEDED: "full"}

# --- craft and crystallization (Recipes.java, RecipeManager, RequestCrystallizeItem) ---------
SM_RECIPE_ADDED = 851  # $s1 has been added (recipe learned, item consumed)
RECIPE_FAIL = {840: "registered", 404: "level_low", 1061: "no_craft", 894: "book_full"}
CRAFT_FAIL = {SM_NOT_ENOUGH_MP: "no_mp", 854: "no_materials", 1135: "in_combat"}
SM_CRYSTALLIZED = 1258  # $s1 has been crystallized
SM_ITEMS_EARNED = 53  # You have earned $s2 $s1(s): [item_id, count] — follows 1258
CRYSTALLIZE_FAIL = {562: "skill_low"}
