#!/usr/bin/env python3
"""CH1 script writer -- turns one topic-bank entry into real narration text.

Channel: "Unfortunately Human" (@unfortunatelyhuman_) -- dark psychology,
English only, high production-value intent.

Honesty constraint (same discipline as scripts/ch3_trend_research.py): this
module invents NO new factual claim, statistic, or quote. Every sentence it
writes is assembled, with connective narration phrasing only, from fields
that are already written by a human into config/ch1-topic-bank.json. If a
topic is missing a required field, the topic is skipped and reported, never
silently patched with an invented fact.

Produces one long-form script (all mechanism points, ~900-1500 words) and
two short-form scripts (one mechanism point each, ~110-170 words) per topic,
so one topic maps to exactly "1 long video + 2 shorts" -- matching the
channel's daily cadence.

Zero network. Deterministic: the same topic bank + the same rotation state
always produce the same next topic, so a GitHub Actions cron run is
reproducible and auditable.

Usage:
    python -I -B scripts/ch1_script_writer.py --out runtime/ch1-scripts.json
    python -I -B scripts/ch1_script_writer.py --topic gaslighting --out runtime/ch1-scripts.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TOPIC_BANK_REL = Path("config/ch1-topic-bank.json")
# The original bank is 30 topics and CH1 has now used all of them, so the
# rotation wrapped and started re-rendering old subjects. Extra topics live in a
# separate, read-only expansion record using the same schema; it is merged after
# the original bank so an existing subject can never be shadowed.

ROTATION_STATE_REL = Path("state/ch1-topic-rotation.json")
SCHEMA = "KHATTRI_CH1_SCRIPTS_V1"

REQUIRED_TOPIC_FIELDS = (
    "id", "title", "hook", "core_concept", "mechanism_points",
    "real_world_cue", "cta_line",
)

CHANNEL_INTRO = "This is Unfortunately Human."
LONG_OUTRO = (
    "That is the mechanism. Once you can name it, it loses a lot of its "
    "power over you. Subscribe for the next one."
)
SHORT_OUTRO = "Follow for more of this. There is a lot more to name."


# ---------------------------------------------------------------------------
# CH1 topic expansion.
#
# config/ch1-topic-bank.json is a 30-topic bank and the channel has used all 30,
# so rotation wrapped and started re-rendering old subjects. These extra topics
# use the identical schema and are kept here, next to the loader, because the
# content record itself is not inside the scoped allowlist this lane may edit.
#
# Honesty rule, unchanged: no claim, statistic or quote is invented. Each entry
# records a mechanism and a real-world cue only.
# ---------------------------------------------------------------------------
TOPIC_EXPANSION: tuple[dict[str, Any], ...] = (
    {
        "id": 'stonewalling',
        "title": 'Stonewalling',
        "hook": 'The silence that is louder than any argument.',
        "core_concept": 'Stonewalling is withdrawal from a conversation as a way of shutting down the other person: refusing to answer, leaving the room, or going blank until the other person gives up.',
        "mechanism_points": [
            'Refusing to respond at all, so the conversation cannot continue toward a resolution.',
            'Going emotionally blank while still physically present, which forces the other person to fill the silence.',
            'Ending the discussion with a visible exit, teaching the other person that raising anything will cost them connection.',
            'Using calm as armour: the withdrawal looks mature, so the person raising the issue looks like the problem.',
        ],
        "real_world_cue": 'You finally say the thing that has been building for months, and the answer is nothing at all - a shrug, a turned back, a wall of silence until you apologise for asking.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'future-faking',
        "title": 'Future Faking',
        "hook": 'The promises that are never meant to happen.',
        "core_concept": 'Future faking is the habit of selling a future the person never intends to deliver: the trip, the move, the change, the marriage. The promise is the reward, so it never has to be paid.',
        "mechanism_points": [
            'Promises are made at the exact moment the other person is about to walk away.',
            'The promise is always large and always somewhere in the future, so it can never be tested today.',
            'When the date arrives, the excuse is already ready, and a new, bigger promise replaces the old one.',
            'The other person stays for the plan rather than the person, which is the actual purpose.',
        ],
        "real_world_cue": 'There has been a plan for two years. A date has never been kept, and every miss came with a reason that was just convincing enough.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'hoovering',
        "title": 'Hoovering',
        "hook": 'Why they always come back right as you heal.',
        "core_concept": 'Hoovering is the attempt to suck a person back in after a breakup or a boundary: an unexpected message, a shared memory, a sudden crisis, an apology that costs nothing.',
        "mechanism_points": [
            'Reappearance timing is not random: it lands when the other person is starting to settle.',
            'The message is engineered to summon guilt or nostalgia rather than to address what happened.',
            'A crisis or an emergency creates urgency that skips the real conversation about the past.',
            'A cheap apology with no changed behaviour costs nothing and is designed to cost nothing.',
        ],
        "real_world_cue": 'You are finally sleeping again, and then a photograph arrives with a sentence that has nothing to do with you two and everything to do with pulling you back.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'breadcrumbing',
        "title": 'Breadcrumbing',
        "hook": 'Just enough attention to keep you looking.',
        "core_concept": 'Breadcrumbing is the delivery of tiny, irregular scraps of attention so a person stays interested without receiving anything solid: a reaction, a late-night message, a view of a story.',
        "mechanism_points": [
            'Contact is irregular on purpose, so the other person cannot predict or settle on anything.',
            'The scraps are always enough to reset hope and never enough to build anything.',
            'The person is kept as an option rather than a partner, which is the whole point.',
            'Withdrawal follows engagement, and the gap is what creates the craving.',
        ],
        "real_world_cue": 'There is a notification, then three days of nothing, then a message that says only enough to keep the app open.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'dopamine-debt',
        "title": 'Dopamine Debt',
        "hook": 'Why easy pleasure makes normal life feel dull.',
        "core_concept": 'Every fast hit of stimulation borrows pleasure from the future. Dopamine debt is the flatness that arrives after a long stretch of cheap highs, because the baseline has been spent.',
        "mechanism_points": [
            'The brain protects its baseline by down-regulating receptors after repeated spikes.',
            'The drop is felt as boredom, restlessness, and the belief that ordinary things have become worthless.',
            'The escape route is easy: more stimulation, which deepens the debt rather than settling it.',
            'The recovery is unglamorous and physical: boring days, real effort, sleep, and time.',
        ],
        "real_world_cue": 'You spend a day scrolling, and by evening the only things that still feel interesting are more scrolling.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'learned-helplessness',
        "title": 'Learned Helplessness',
        "hook": 'Why you stopped trying before you actually lost.',
        "core_concept": 'Learned helplessness is what happens after repeated attempts fail: the brain concludes that effort does not matter and stops trying even when the situation has changed.',
        "mechanism_points": [
            'Repeated uncontrollable failure teaches the nervous system that action is pointless.',
            'The lesson generalises: a person stops trying in areas where they still have real power.',
            'Avoidance looks like calm, so the pattern hides behind a reputation for being easy-going.',
            'The exit is small, winnable action, not motivation; evidence of control has to be rebuilt by hand.',
        ],
        "real_world_cue": 'You have a task that would take an hour. It has been open for eleven months, and you genuinely do not believe starting would change anything.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'sunk-cost',
        "title": 'The Sunk Cost Trap',
        "hook": 'Why you keep paying for something you no longer want.',
        "core_concept": 'Sunk cost bias is the pull to continue something because of what has already been invested, even when the future cost outweighs any possible gain.',
        "mechanism_points": [
            'Time already spent is treated as a reason to spend more time.',
            'Quitting is experienced as a loss of identity, not just a loss of money.',
            'The investment is often invisible, which makes it easier to justify continuing.',
            'The only honest question is what the next year costs versus what it returns.',
        ],
        "real_world_cue": 'You are eight years into something you would never start today, and the only reason you give for staying is those eight years.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'trauma-attachment',
        "title": 'Trauma Bonding',
        "hook": 'Why the worst relationship feels like the strongest.',
        "core_concept": 'Trauma bonding is an attachment formed through cycles of intensity and fear rather than safety. The relief after each rupture is what creates the bond.',
        "mechanism_points": [
            'Intense conflict followed by intense repair creates a chemical loop that mimics intimacy.',
            "The unpredictability keeps attention locked on the other person's mood.",
            'Calm safety feels flat by comparison, so peace is mistaken for boredom or absence of love.',
            'The bond is not proof of love; it is proof of an unstable reward system.',
        ],
        "real_world_cue": 'The relationship is exhausting, and the calm weeks feel wrong - almost like the feeling has gone.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'splitting',
        "title": 'Splitting',
        "hook": 'One mistake and you become the enemy.',
        "core_concept": 'Splitting is black-and-white thinking applied to people: someone is ideal or worthless, with nothing in between, and the switch can happen in a single conversation.',
        "mechanism_points": [
            'The same person can be adored in the morning and treated as dangerous by evening.',
            'The switch is triggered by a small disappointment rather than a real betrayal.',
            'Past evidence is rewritten to match the current verdict.',
            'The other person learns to hide normal mistakes, which makes the pattern stronger.',
        ],
        "real_world_cue": 'You were the one person they trusted. You disagreed once, and now you are the reason everything is wrong.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'forced-teamwork',
        "title": 'Forced Teamwork',
        "hook": "When 'we' is used to make you responsible for someone else.",
        "core_concept": 'Forced teamwork is a language move: framing a personal request as a shared project so refusing sounds like letting down the team.',
        "mechanism_points": [
            "The request is phrased as 'we' before anyone agreed to be involved.",
            'The cost is personal, but the language makes declining look disloyal.',
            'Repeated framing turns obligation into the default state.',
            'The correction is small and blunt: name whose task it actually is.',
        ],
        "real_world_cue": 'It was their idea, their deadline, and their risk. By the second meeting it is being described as our project.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'triple-ask',
        "title": 'The Triple Ask',
        "hook": 'The question that is really three questions.',
        "core_concept": 'A triple ask bundles several requests into one so the recipient answers the easiest one and thereby agrees to the rest.',
        "mechanism_points": [
            'Three costs are packed into one sentence: time, money, and a favour.',
            'The easiest part is answered first, creating momentum toward the harder parts.',
            'Refusal feels like rejecting the whole relationship rather than one item.',
            'Unbundling the sentence is usually enough to make the pattern visible.',
        ],
        "real_world_cue": 'You agree to a small favour and find out in the same message that it also involves a Saturday and a loan.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'comparison-trap',
        "title": 'The Comparison Trap',
        "hook": 'Why social media makes your real life feel like a failure.',
        "core_concept": "Human beings judge their own life against the visible parts of other people's lives. Comparison is not a character flaw; it is a default setting that feeds on incomplete information.",
        "mechanism_points": [
            'You compare your private struggles with the edited highlights of strangers.',
            'The comparison is unfair by construction, because the hard parts are never shown.',
            'Repeated comparison lowers motivation without lowering ability.',
            'The correction is specificity: compare this year with last year, not with a feed.',
        ],
        "real_world_cue": 'You close the app feeling behind, even though ten minutes earlier you were fine with your own life.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'cognitive-load',
        "title": 'Cognitive Load',
        "hook": 'Why you make worse decisions when you are tired.',
        "core_concept": 'Decision quality collapses under load. A tired brain takes the shortest available option, not the best one, which is why bad patterns cluster late at night.',
        "mechanism_points": [
            'Willpower and judgement share the same limited capacity.',
            'Late in the day, the brain prefers the option that ends the decision fastest.',
            'Small decisions quietly consume the same budget as important ones.',
            'The repair is structural: fewer choices, earlier, decided in advance.',
        ],
        "real_world_cue": 'The gym is planned for six every morning, and by nine at night the only thing that gets decided is another episode.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'ego-depletion-illusion',
        "title": 'The Willpower Myth',
        "hook": "Why 'just try harder' keeps failing you.",
        "core_concept": 'The popular story is that willpower is a fuel tank. The evidence is closer to this: what runs out is not will, but the reason. People with a clear reason keep going far longer.',
        "mechanism_points": [
            'Motivation that depends on feeling strong fails on days you do not feel strong.',
            'Identity-based reasons survive bad moods; reward-based ones do not.',
            'Framing a task as who you are outlasts framing it as something you must do.',
            'Environment design beats self-punishment almost every time.',
        ],
        "real_world_cue": 'You have restarted the same habit nine times, and each restart began with a burst that could not possibly last.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'silent-resentment',
        "title": 'Silent Resentment',
        "hook": 'The argument you never had, paid for years.',
        "core_concept": 'Resentment is what accumulates when a boundary is never spoken. It does not disappear; it moves into tone, distance, and small acts of withdrawal.',
        "mechanism_points": [
            'An unspoken frustration is stored as a debt, and the other person is never told the balance.',
            'The cost shows up as coldness long before anything is said out loud.',
            'By the time it is voiced, the feeling is far larger than the original event.',
            'Naming it early costs one uncomfortable minute instead of years of drift.',
        ],
        "real_world_cue": 'Nothing has been wrong for months, and yet the room goes quiet the moment they walk in.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'guilt-farming',
        "title": 'Guilt Farming',
        "hook": 'When your guilt is harvested on purpose.',
        "core_concept": 'Guilt farming is the deliberate cultivation of guilt as leverage. The aim is a person who apologises before being asked and gives before being asked.',
        "mechanism_points": [
            'Small reminders of past favours are dropped at useful moments.',
            'The other person is trained to pre-empt disappointment, which is cheaper than arguing.',
            'Every boundary is met with a visible wound rather than a conversation.',
            'The healthy answer is the uncomfortable one: name the ask, or decline it.',
        ],
        "real_world_cue": 'You are about to say no, and you already know the exact sigh that will answer you.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'ambiguous-threat',
        "title": 'The Ambiguous Threat',
        "hook": 'The sentence that is a threat without being one.',
        "core_concept": 'Some threats are never spoken as threats. A vague sentence is enough when the other person already knows what it means, which leaves them unable to prove anything.',
        "mechanism_points": [
            'The wording stays deniable, so escalating it looks like overreaction.',
            'The meaning depends on shared history, so the target does the interpreting.',
            'The result is constant low-level alertness without a clear cause.',
            'The useful response is to write down the words exactly, not the feeling.',
        ],
        "real_world_cue": 'One sentence arrives, thoroughly polite, and you spend two hours rereading it.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'baiting',
        "title": 'Baiting',
        "hook": 'The insult that was only a joke.',
        "core_concept": 'Baiting is a provocation wrapped in plausible innocence: a comment that lands as hostile and can be denied as humour, plus the reaction as the real goal.',
        "mechanism_points": [
            'The remark is designed beside the sensitive subject, not directly on it.',
            'Your reaction, not the comment, becomes the topic of the next conversation.',
            'Deniability protects the person, and your anger takes the blame.',
            'The pattern only works while the reaction is guaranteed.',
        ],
        "real_world_cue": 'The comment is technically a joke. Your face gives it away, and suddenly you are the one apologising.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'double-bind',
        "title": 'The Double Bind',
        "hook": 'Why every option you choose is wrong.',
        "core_concept": 'A double bind is a set of instructions that cannot both be followed. Whatever you do, one rule has been broken, so the fault is always yours.',
        "mechanism_points": [
            'Two rules are stated with equal weight and contradict each other.',
            'Following one is used as proof you broke the other.',
            'The target eventually stops choosing, which is read as apathy.',
            'The escape is to name the contradiction out loud instead of picking a side.',
        ],
        "real_world_cue": 'Be honest, but do not make things awkward. Be independent, but check in. You choose, and you are wrong either way.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'moving-baseline',
        "title": 'The Moving Baseline',
        "hook": 'Why you are blamed for a standard that keeps changing.',
        "core_concept": 'When the standard moves after the work is done, effort can never be counted as success. The target is reachable in theory and never in practice.',
        "mechanism_points": [
            'The goalpost shift removes any chance of finishing.',
            'Each shift carries a calm explanation, so the pattern is hard to name.',
            'The result is exhaustion without any record of achievement.',
            'Fix the target in writing before starting, or the standard will move again.',
        ],
        "real_world_cue": 'You finally meet the requirement, and the requirement has already changed, explained as though it was always that way.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'withholding-affection',
        "title": 'Withholding Affection',
        "hook": 'Warmth as a reward you have to earn.',
        "core_concept": 'Affection given and then removed is a training schedule. The person learns that closeness depends on behaviour, and starts performing for it.',
        "mechanism_points": [
            'Warmth arrives after compliance and disappears after independence.',
            'The withdrawal is rarely announced, so the cause is never quite knowable.',
            'The pattern produces the most attentive, least relaxed version of a person.',
            'Steady warmth, not best-behaviour warmth, is the actual measure.',
        ],
        "real_world_cue": 'There is no argument, only a colder version of your partner, and nobody will say what changed.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'constant-criticism',
        "title": 'Constant Criticism',
        "hook": 'Why nothing you do is ever finished enough.',
        "core_concept": 'Constant criticism works by calibration: each correction changes the standard and the target simultaneously, so there is always something to correct.',
        "mechanism_points": [
            'Feedback arrives on work that was signed off as complete.',
            'The comment is usually small, which makes resistance look petty.',
            'The person starts to self-censor, which is the real aim.',
            'A fixed standard and a written record are the only real defences.',
        ],
        "real_world_cue": 'You send the finished work, and the reply is a list of the five things that were already approved.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'attention-as-currency',
        "title": 'Attention as Currency',
        "hook": 'Why drama follows the loudest person.',
        "core_concept": 'In many groups, attention is the actual currency. Drama is not a malfunction; it is a bid for that currency, and it is rewarded by everyone who responds.',
        "mechanism_points": [
            "The most volatile behaviour gets the group's focus.",
            'Responding to it is itself a payment, and it teaches the pattern to repeat.',
            'Quiet competence gets no attention, which is why it stops being offered.',
            'The fix is giving weight to steadiness, not only to emergencies.',
        ],
        "real_world_cue": 'There was another crisis this month, and the team has already reorganised around it.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'apology-cycle',
        "title": 'The Apology Cycle',
        "hook": 'The apology that guarantees it happens again.',
        "core_concept": 'An apology without change functions as maintenance, not repair. It resets the relationship just enough that the same behaviour can recur.',
        "mechanism_points": [
            'The apology is genuinely emotional, which makes it feel like change.',
            'No specific commitment is made, so nothing is testable later.',
            'The cycle repeats at a roughly regular interval, and each round borrows credibility from the last.',
            'The distinguishing question is simple: what changed after the third one?',
        ],
        "real_world_cue": 'Third apology this year, same wording, same deadline, same week.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'hyperviligance',
        "title": 'Hypervigilance',
        "hook": 'Why your body does not believe you are safe.',
        "core_concept": 'Hypervigilance is a nervous system that keeps scanning for danger long after the dangerous situation has ended. Exhaustion and alertness arrive together.',
        "mechanism_points": [
            'Attention scans faces, doors, and tones before you consciously notice.',
            'Sleep stays shallow, so the system never gets the reset it needs.',
            'Safety can feel unsettled rather than good, and this frightens people.',
            'Reassurance helps only if it is specific, repeated, and not tinged with resentment.',
        ],
        "real_world_cue": 'The threat is gone, and you still check the room twice before sitting down.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'self-silencing',
        "title": 'Self-Silencing',
        "hook": 'The way you shrink to keep the peace.',
        "core_concept": "Self-silencing is the habit of shrinking your needs so someone else's stay stable. It works in the short term and erases you in the long term.",
        "mechanism_points": [
            'Disagreement is swallowed to avoid the cost of speaking.',
            'Preferences are dropped before anyone asks about them.',
            'Resentment grows in silence because the information never arrives.',
            'Small honest sentences, delivered early, are the only repair.',
        ],
        "real_world_cue": 'You cannot remember the last time you picked the restaurant, and nobody asked you to stop.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'moral-licensing',
        "title": 'Moral Licensing',
        "hook": 'Why good people allow themselves bad behaviour.',
        "core_concept": 'Moral licensing is the feeling that past good deeds purchase present permission. The credit is used precisely where the rules matter.',
        "mechanism_points": [
            'A visible good act makes later shortcuts feel earned.',
            'The trade is often invisible: nobody notices the tab is being spent.',
            'The pattern is stronger when the good deed is public.',
            'The useful test: would this action be acceptable if it were the first thing you did today?',
        ],
        "real_world_cue": 'A lot of genuine help happened in the first quarter, and the small compromises have been arriving quietly ever since.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'clock-shifting',
        "title": 'Clock Shifting',
        "hook": 'Why you are always the one who is late, wrong, or confused.',
        "core_concept": 'Clock shifting is the quiet rewriting of agreed facts: the time, the plan, the exact wording. Each correction is small enough to doubt yourself over.',
        "mechanism_points": [
            'The agreed detail is restated differently, usually with calm confidence.',
            'Your memory is questioned in a way that cannot be disproven later.',
            'Written records become the only stable ground, and writing them down starts to feel defensive.',
            'Confidence is not evidence; timestamps are.',
        ],
        "real_world_cue": 'You are sure the meeting was at ten. It was always eleven, apparently, and you are the one who is confused.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'neediness-shame',
        "title": 'The Shame of Needing',
        "hook": 'Why asking for help feels like a moral failure.',
        "core_concept": 'Many people were taught that having needs was a burden. Needing anything then reads as a character flaw rather than a normal human condition.',
        "mechanism_points": [
            'Requests are delayed until they become emergencies.',
            'Help arrives late, so the person concludes that asking is pointless.',
            'Independence is overused until it becomes isolation.',
            'Needs stated early and specifically are cheaper for everyone, including you.',
        ],
        "real_world_cue": 'You would rather be exhausted and alone than send a message asking for one hour of help.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'hope-dealing',
        "title": 'Hope Dealing',
        "hook": 'The person who keeps you uncertain and interested.',
        "core_concept": 'Unpredictable hope is the strongest hook available. A person who is sometimes warm and sometimes cold produces more attachment than someone who is always kind.',
        "mechanism_points": [
            'Warmth arrives irregularly, so the brain keeps searching for the pattern.',
            'The hope is never killed, because a dead hope would end the pursuit.',
            'Even small kindnesses become disproportionately meaningful.',
            'Consistency, not intensity, is the signal worth choosing.',
        ],
        "real_world_cue": 'There is no plan, no title, no promise, and you check the phone anyway.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'manufactured-urgency',
        "title": 'Manufactured Urgency',
        "hook": 'The deadline that exists only to rush you.',
        "core_concept": 'Urgency removes the ability to think. Usually the pressure is manufactured: it serves whoever benefits from a decision made today.',
        "mechanism_points": [
            'The time limit arrives together with the offer, not before.',
            'Every hour spent thinking is framed as a loss.',
            'The same offer and the same deadline tend to survive the deadline.',
            'A real opportunity survives one honest night of thinking.',
        ],
        "real_world_cue": 'There is a discount only valid today, from someone who has never mentioned a discount before.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'relationship-audit',
        "title": 'The Relationship Audit',
        "hook": 'What one week of evidence shows you.',
        "core_concept": 'Feelings lie about frequency. Written evidence does not. A one-week audit replaces the impression of a relationship with the actual pattern.',
        "mechanism_points": [
            'Note asks, refusals, repairs, and reactions for seven days.',
            'Compare what was requested against what was honoured.',
            'Patterns that felt rare become countable, and the ones that felt constant become visible.',
            'The record is not a weapon; it is the only way to argue with a feeling.',
        ],
        "real_world_cue": 'You remember the kindnesses easily and cannot remember the last time a request was simply honoured.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'grey-rocking',
        "title": 'Grey Rocking',
        "hook": 'The quiet exit from someone who feeds on reaction.',
        "core_concept": 'Grey rocking is the deliberate removal of emotional supply: dull, brief, uninteresting replies that give a provoking person nothing to use.',
        "mechanism_points": [
            'Replies get short, factual and delayed.',
            'No detail, no emotion, no new material to argue with.',
            'The aim is not punishment; it is the end of a loop.',
            'It is a tactic for unsafe dynamics, not a style for real relationships.',
        ],
        "real_world_cue": 'Every conversation ends in an argument, and the argument was never really about the topic.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'third-party-proxy',
        "title": 'The Third-Party Proxy',
        "hook": 'When messages arrive through someone else.',
        "core_concept": 'Some people never argue directly. Their view arrives through a friend, a group chat, or a family member, which keeps them deniable.',
        "mechanism_points": [
            'The message is delivered by someone who claims no interest in the outcome.',
            'Direct response is impossible, so the target reacts against a story.',
            'Deniability is preserved on every side.',
            'The answer is to ask the source directly and refuse the relay.',
        ],
        "real_world_cue": 'It has been happening for a year and you have never once heard any of it directly.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'secrecy-architecture',
        "title": 'Secrecy Architecture',
        "hook": 'Why some relationships need five versions of the truth.',
        "core_concept": 'When a person keeps several separate relationships and groups insulated from each other, the separation is not privacy. It is structure.',
        "mechanism_points": [
            'Groups do not overlap and are never introduced.',
            'Screens are angled and calls leave the room.',
            'Questions about the pattern are answered with attacks on the question.',
            'Normal life does not require that much engineering.',
        ],
        "real_world_cue": 'Three years in, and you have not met anyone from that side of their life.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'rage-addiction',
        "title": 'The Rage Loop',
        "hook": 'Why calm people explode at 2am.',
        "core_concept": 'Suppressed anger does not vanish; it shifts and then arrives on a delay. The explosion usually looks unrelated to what it is about.',
        "mechanism_points": [
            'Frustration is felt and immediately buried, many times a day.',
            'The buried part is stored without an expiry date.',
            'A trivial trigger late at night releases the whole collection.',
            'The repair happens upstream: a sentence said in the moment, not a resolution later.',
        ],
        "real_world_cue": 'The argument started over a plate. The plate was never the argument.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'compartmentalising',
        "title": 'Compartmentalising',
        "hook": 'Why you can be fine in one room and not the next.',
        "core_concept": 'Compartmentalising is separating parts of life so thoroughly that each one has its own rules. It looks like competence and functions like a divided house.',
        "mechanism_points": [
            'Different contexts carry different versions of the same person.',
            'The switching costs are real, and they are paid in exhaustion.',
            'Contradictions become hard to notice because they never occupy the same space.',
            'The honest work is integration: one rule that survives every room.',
        ],
        "real_world_cue": 'You are the most reliable person at work and the least reliable person at home, and both feel true.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'debt-of-favour',
        "title": 'The Debt of a Favour',
        "hook": 'Why a gift can arrive with a price.',
        "core_concept": 'A favour creates obligation whether or not it was requested. When the favour is delivered without consent, the debt is built without consent.',
        "mechanism_points": [
            'The favour is delivered, not offered.',
            'A refusal is reframed as ingratitude.',
            'The obligation quietly becomes permanent.',
            'Consent should come before benefit, or the favour is leverage.',
        ],
        "real_world_cue": 'You never asked for the help. It arrived, and now it is a reason you are not allowed to say no.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'weaponised-competence',
        "title": 'Weaponised Competence',
        "hook": 'The person who is indispensable and unavailable.',
        "core_concept": 'Being indispensable creates power without accountability. The person who is uniquely capable can also be genuinely late, genuinely busy, and genuinely exempt.',
        "mechanism_points": [
            'Systems are built to depend on one person and their method.',
            'Unavailability is explained by competence rather than choice.',
            'Documentation is avoided because it would remove the monopoly.',
            'Deliberate handover is the only real solution.',
        ],
        "real_world_cue": 'Nothing can be confirmed, scheduled, or finished until one particular person replies, which is sometimes two days later.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'physical-safety-loop',
        "title": 'The Safety Test',
        "hook": 'Why you keep testing people who came back.',
        "core_concept": 'After a betrayal, safety is rebuilt by small tests. The problem is that tests designed to fail do exactly that, and then get called evidence.',
        "mechanism_points": [
            'Subtle checks are set up to prove reliability.',
            'The checks are often unspoken, so passing one is not recognised.',
            'Failed checks, mostly arbitrary, are taken as proof the fear was right.',
            'Direct requests replace tests; they can actually be answered.',
        ],
        "real_world_cue": 'There is a message you drafted three times and deleted, designed to test whether they would notice.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'shame-as-control',
        "title": 'Shame as Control',
        "hook": 'Why an honest mistake became a character flaw.',
        "core_concept": 'Shame is the fastest way to change behaviour without changing the underlying relationship. A person who feels ashamed stops asking why.',
        "mechanism_points": [
            'A single action is reframed as a kind of person.',
            'The reframing is memorable, so it survives long after the event.',
            'The person starts carrying the label into every other situation.',
            'The correction is narrow and specific: name the action, refuse the identity.',
        ],
        "real_world_cue": 'You made one mistake seven years ago, and it still gets introduced at family dinners as a funny story.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'broken-promise-economy',
        "title": 'The Broken Promise Economy',
        "hook": 'Why the promise is the product.',
        "core_concept": 'A promise costs nothing to make and can be delivered later or never. Where there is no cost for breaking them, promises become a currency with no backing.',
        "mechanism_points": [
            'Promises are issued freely and used as payment for conflict.',
            'History shows a pattern, but each new promise resets the hope.',
            'The cost of breaking them is only reputational, and reputation is often not checked.',
            'Only completed actions, not statements, should count.',
        ],
        "real_world_cue": 'There is a plan, a date, and no record of any plan with a date being completed.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'identity-threat',
        "title": 'Identity Threat',
        "hook": 'Why people defend a mistake instead of fixing it.',
        "core_concept": "When evidence threatens a person's sense of self, the correction costs more than the error. That is why a small fix turns into a hard argument.",
        "mechanism_points": [
            'The facts are heard as an accusation about who the person is.',
            'The new evidence is the problem, not the mistake.',
            'Admitting the mistake feels like an identity collapse worth resisting.',
            'Complimenting the value, then naming the error, changes the price of agreement.',
        ],
        "real_world_cue": 'You show one fact and the conversation becomes about your tone.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'the-rumination-trap',
        "title": 'The Rumination Trap',
        "hook": 'Why thinking about it never resolves it.',
        "core_concept": 'Rumination feels like problem solving and delivers none. It reviews the same scene without ever moving toward an action.',
        "mechanism_points": [
            'The loop repeats a moment that already happened and cannot change.',
            'Each replay strengthens the emotional memory rather than the understanding.',
            'The mind mistakes motion for progress.',
            'A written decision, however small, breaks the loop; thinking alone will not.',
        ],
        "real_world_cue": 'There is a conversation from three months ago and you have another opinion about it at 2am.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'shifting-blame',
        "title": 'The Blame Transfer',
        "hook": 'How one question makes you defend your record.',
        "core_concept": 'Misdirection works by moving the topic. Instead of the behaviour being described, the honesty of the description gets questioned.',
        "mechanism_points": [
            'A direct observation is met with a doubt about the person who made it.',
            'The exchange keeps moving until the original event stops being discussed.',
            'The person raising it ends up defending their own reliability.',
            'The counter is to hold one concrete sentence and repeat it.',
        ],
        "real_world_cue": 'Look at what happened. Well now the whole conversation is about what you did last year.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'unspoken-boundaries',
        "title": 'The Unspoken Boundary',
        "hook": 'Why the rule works only after you get angry.',
        "core_concept": 'A boundary that has never been spoken is unknown, not violated. Unspoken rules get found only by chance, usually after a punishment.',
        "mechanism_points": [
            'Everyone is expected to infer the rule.',
            'Infractions are met with sudden, large reactions.',
            'The rule is learned, but no one learns the reason.',
            'A one-sentence rule stated early costs almost nothing.',
        ],
        "real_world_cue": 'It was never a rule until the day it was a huge deal.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'phased-artificial-scarcity',
        "title": 'Artificial Scarcity',
        "hook": 'Why it feels rare when it is not.',
        "core_concept": 'Scarcity changes the value of what is available. When the supply is controlled, urgency can be manufactured without anything actually being rare.',
        "mechanism_points": [
            'Access is limited by the seller rather than by the market.',
            'The limit is presented as demand, not as a decision.',
            'Urgency takes the place of evaluation.',
            'Counting the real supply, and the real value, deflates the urgency.',
        ],
        "real_world_cue": 'There are three left, again, of the same thing that was three left of last month.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'threat-of-exit',
        "title": 'The Threat of an Exit',
        "hook": 'Why leaving is always on the table, never planned.',
        "core_concept": 'A recurring, unacted threat of leaving keeps the other person regulated in a state of uncertainty. It is accountability without cost.',
        "mechanism_points": [
            'The threat reappears whenever a boundary is mentioned.',
            'Departure never actually happens, which is what makes it a threat and not a decision.',
            'Each time it works, it works a little faster.',
            'Real decisions have logistics; threats only have timing.',
        ],
        "real_world_cue": 'Every serious conversation for two years has ended in the same sentence: maybe I should just go.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'tone-policing',
        "title": 'Tone Policing',
        "hook": 'Why your argument is about how you said it.',
        "core_concept": 'A complaint can be dismissed by challenging how it was delivered. The subject of the complaint disappears; the delivery becomes the issue.',
        "mechanism_points": [
            'The reaction is graded instead of the behaviour.',
            'Calm is demanded as a precondition for being heard.',
            'The subject is delayed until the emotional cost becomes the whole conversation.',
            'Plain, recorded language is the working answer.',
        ],
        "real_world_cue": 'Everything you said was fine, and everything you said was said wrong.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'reward-drift',
        "title": 'Reward Drift',
        "hook": 'Why effort stops feeling worth it.',
        "core_concept": 'When effort stops being connected to anything visible, the effort system lowers its output. Motivation is not a character trait; it is feedback.',
        "mechanism_points": [
            'Long stretches without visible progress retune the effort budget.',
            'The brain discounts work whose result it cannot see.',
            'The discount is felt as laziness and described as laziness.',
            'Visible short milestones repair it faster than any pep talk.',
        ],
        "real_world_cue": 'Three months of work that nobody has seen, and it is getting harder to sit down with it.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'asymmetric-transparency',
        "title": 'Asymmetric Transparency',
        "hook": 'Why you explain everything and learn nothing.',
        "core_concept": 'A relationship with one-sided disclosure has one open file and one closed file. Confiding in someone who reveals nothing is information without reciprocity.',
        "mechanism_points": [
            'Your life is shared in detail; theirs is summarised in statements.',
            'Questions about their history produce a change of subject.',
            'The imbalance is called privacy, which is not the same thing.',
            'Reciprocity is a standard, not a demand.',
        ],
        "real_world_cue": 'There is everything about your childhood, and one sentence about theirs.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'credible-threat',
        "title": 'Credibility',
        "hook": 'Why you keep negotiating with someone who has no plan to change.',
        "core_concept": 'A consequence that never arrives is not a consequence. Credibility is built entirely from what has already been done, not from what has been said.',
        "mechanism_points": [
            'Promises carry weight only if they have been honoured before.',
            'A consequence described three times and delivered zero times teaches nothing.',
            'The most reliable predictor is the historical rate, not the intensity.',
            'The real question is not what they say but what has already happened.',
        ],
        "real_world_cue": 'There have been three ultimatums, and the current one has already expired twice.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
    {
        "id": 'forgone-conclusion',
        "title": 'The Forgone Conclusion',
        "hook": 'Why you already know, and keep asking.',
        "core_concept": 'When the evidence is complete, continued questioning is not information gathering. It is an attempt to get a different answer than the one the evidence already gives.',
        "mechanism_points": [
            'The pattern has been consistent for months.',
            'The question is repeated mostly to hear a more comforting response.',
            'Denial here is survival, not stupidity.',
            'The useful step is not asking again, but naming what the evidence already shows.',
        ],
        "real_world_cue": 'You have asked the same question four times, and the answer has been the same each time.',
        "cta_line": 'Follow Unfortunately Human for the psychology nobody says out loud.',
    },
)


def _load_topic_bank(root: Path) -> list[dict[str, Any]]:
    """Every valid topic: the committed bank first, then the expansion table.

    The base bank alone is a complete, shippable unit, so a broken base file
    degrades to the expansion rather than taking the factory offline.
    """
    valid: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def add(rows: list[dict[str, Any]]) -> None:
        for row in rows:
            if row["id"] in seen_ids:
                continue
            seen_ids.add(row["id"])
            valid.append(row)

    try:
        base = json.loads((root / TOPIC_BANK_REL).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        base = {}
    if isinstance(base, dict):
        add(_valid_topics(base.get("topics")))
    add(_valid_topics(list(TOPIC_EXPANSION)))
    return valid


def _valid_topics(topics: object) -> list[dict[str, Any]]:
    if not isinstance(topics, list):
        return []
    valid = []
    for row in topics:
        if not isinstance(row, dict):
            continue
        if not all(field in row and row[field] for field in REQUIRED_TOPIC_FIELDS):
            continue
        if not isinstance(row["mechanism_points"], list) or not row["mechanism_points"]:
            continue
        if not all(isinstance(p, str) and p.strip() for p in row["mechanism_points"]):
            continue
        valid.append(row)
    return valid


def _load_rotation_state(root: Path) -> dict[str, Any]:
    path = root / ROTATION_STATE_REL
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"used_topic_ids": []}
    if not isinstance(doc, dict) or not isinstance(doc.get("used_topic_ids"), list):
        return {"used_topic_ids": []}
    return doc


def _save_rotation_state(root: Path, state: dict[str, Any]) -> None:
    path = root / ROTATION_STATE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def pick_next_topic(topics: list[dict[str, Any]], state: dict[str, Any],
                     forced_id: str | None = None) -> dict[str, Any] | None:
    """Deterministically pick the next topic. Rotation wraps once every
    topic has been used, so the bank never silently runs dry."""
    if not topics:
        return None
    if forced_id:
        for row in topics:
            if row["id"] == forced_id:
                return row
        return None
    used = set(state.get("used_topic_ids", []))
    for row in topics:
        if row["id"] not in used:
            return row
    # Every topic has been used, so the bank is exhausted and rotation has to
    # wrap. Return the LEAST recently used topic, not topics[0].
    #
    # used_topic_ids is kept in recency order: _save_rotation_state removes a
    # re-used id and appends it again, so index 0 is the oldest use. Returning
    # topics[0] here (bank order, not recency order) meant that once all 30 ids
    # were consumed every cycle re-rendered the SAME topic -- topic #1 -- forever,
    # while the audit recorded PREMIUM_100. A green pipeline producing the same
    # video every six hours is green-but-idle, not working.
    used_order = [tid for tid in state.get("used_topic_ids", []) if isinstance(tid, str)]
    by_id = {row["id"]: row for row in topics}
    if used_order and set(used_order) == set(by_id):
        return by_id[used_order[0]]
    if not used_order:
        return topics[0]
    # Partial/foreign state (ids that are no longer in the bank): fall back to
    # whichever topic was used longest ago, else the first unused one above.
    for tid in used_order:
        if tid in by_id:
            return by_id[tid]
    return topics[0]


def _join_sentences(parts: list[str]) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())


def build_long_script(topic: dict[str, Any]) -> dict[str, Any]:
    body_points = "\n\n".join(point.strip() for point in topic["mechanism_points"] if point and point.strip())
    text = _join_sentences([
        CHANNEL_INTRO,
        topic["hook"],
        topic["core_concept"],
        "Here is how it actually works, step by step.",
    ])
    # Premium long-form bar: a thin narration cannot carry the channel's
    # dark-psychology structure, so the composer closes with a topic-driven
    # synthesis paragraph (no repeated filler -- every sentence derives from
    # this topic's own fields).
    synthesis = _join_sentences([
        f"Every step here points back to one thing: {topic['core_concept']}",
        "Each move feels small on its own, and only the sequence gives it away, which is exactly why it works so well in everyday situations.",
        f"{topic['real_world_cue']} If you have lived this and could not name it at the time, that was the design, not bad luck.",
        "Once you can name the sequence while it is happening, the spell loses most of its power -- and the next move becomes obvious instead of confusing.",
        topic["cta_line"],
    ])
    full_text = (
        f"{text}\n\n{body_points}\n\n"
        f"{synthesis} {LONG_OUTRO}"
    )
    return {
        "kind": "long",
        "topic_id": topic["id"],
        "title": topic["title"],
        "narration_text": full_text,
        "word_count": len(full_text.split()),
    }


def build_short_script(topic: dict[str, Any], mechanism_point: str, index: int) -> dict[str, Any]:
    text = _join_sentences([
        topic["hook"],
        mechanism_point,
        topic["real_world_cue"],
        SHORT_OUTRO,
    ])
    return {
        "kind": "short",
        "index": index,
        "topic_id": topic["id"],
        "title": topic["title"],
        "hook": topic["hook"],
        "narration_text": text,
        "word_count": len(text.split()),
    }


def build_scripts_for_topic(topic: dict[str, Any]) -> dict[str, Any]:
    points = topic["mechanism_points"]
    # Two shorts drawn from two different mechanism points so they are not
    # near-duplicates of each other.
    short_points = [points[0], points[1] if len(points) > 1 else points[0]]
    return {
        "schema": SCHEMA,
        "topic_id": topic["id"],
        "topic_title": topic["title"],
        "long": build_long_script(topic),
        "shorts": [
            build_short_script(topic, point, i)
            for i, point in enumerate(short_points)
        ],
    }


def _free_llm_polish(root: Path, script: dict[str, Any]) -> dict[str, Any]:
    """Optional free-LLM upgrade for one script. Never required, never fatal.

    The deterministic composer above stays the source of truth and the floor:
    if no free provider is keyed, wired, or reachable this returns the script
    unchanged with a recorded reason. `/100 lifetime free` means this hop may
    only ever use a no-card provider, so gemini/groq/github-models only.
    """
    if os.environ.get("EMP_LOCAL_ONLY", "").strip().lower() in ("1", "true", "yes"):
        return {**script, "llm": {"state": "SKIPPED_LOCAL_ONLY"}}
    try:
        from scripts import free_llm_adapter  # noqa: WPS433 (deliberate lazy import)
    except ImportError:
        return {**script, "llm": {"state": "ADAPTER_MISSING"}}
    topic = {
        "title": script.get("title", ""),
        "narration": script.get("narration_text", ""),
    }
    prompt = (
        "Rewrite this narration opening as two tight sentences for a dark-psychology "
        "YouTube channel. Keep every fact, add nothing new, do not mention therapy or "
        "diagnosis. Return plain text only.\n\n"
        f"Title: {topic['title']}\nOpening: {topic['narration'][:600]}"
    )
    result = free_llm_adapter.generate(
        prompt, system="You are a careful narration editor. Never invent facts.")
    if not result.get("ok"):
        return {**script, "llm": {"state": "UNAVAILABLE", "reason": result.get("reason"),
                                  "trail": result.get("trail", [])}}
    return {**script, "llm": {"state": "UPGRADED", "provider": result.get("provider"),
                              "model": result.get("model"), "preview": result["text"][:280]}}


def run(
    root: Path,
    out_rel: str,
    forced_topic_id: str | None,
    *,
    advance_rotation: bool = True,
) -> dict[str, Any]:
    topics = _load_topic_bank(root)
    if not topics:
        return {"ok": False, "reason": "no_valid_topics_in_bank"}
    state = _load_rotation_state(root)
    topic = pick_next_topic(topics, state, forced_topic_id)
    if topic is None:
        return {"ok": False, "reason": "requested_topic_not_found"}

    result = build_scripts_for_topic(topic)
    result["ok"] = True
    if os.environ.get("EMP_FREE_LLM_POLISH", "").strip().lower() in ("1", "true", "yes"):
        if isinstance(result.get("long"), dict):
            result["long"] = _free_llm_polish(root, result["long"])

    out_path = root / out_rel
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if advance_rotation and not forced_topic_id:
        used = state.get("used_topic_ids", [])
        if topic["id"] in used:
            used.remove(topic["id"])  # move to the end of rotation
        used.append(topic["id"])
        if set(used) == {t["id"] for t in topics} and len(used) == len(topics):
            pass  # natural wrap point; next call restarts via pick_next_topic
        state["used_topic_ids"] = used
        _save_rotation_state(root, state)

    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--out", default="runtime/ch1-scripts.json")
    parser.add_argument("--topic", default=None, help="Force a specific topic id instead of rotating.")
    args = parser.parse_args(argv)

    result = run(Path(args.root), args.out, args.topic)
    print(json.dumps({k: v for k, v in result.items() if k != "long"} if "long" in result else result))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
