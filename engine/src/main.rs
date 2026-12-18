use mtg_engine::{
    db::CardLibrary, scenario::default_answer, seat::CommanderRules, Action, CardDb, Decision,
    Event, Game, PlayerId, Zone,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    collections::BTreeMap,
    io::{self, BufRead, Write},
    sync::Arc,
};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

#[derive(Deserialize)]
struct Deck {
    commanders: Vec<String>,
    main: BTreeMap<String, u16>,
}

fn start(decks: &[Deck], seed: u64) -> Result<(Game, Vec<Event>)> {
    if !matches!(decks.len(), 2 | 4) {
        return Err(format!("expected 2 or 4 decks, got {}", decks.len()).into());
    }
    let mut db = CardDb::from_dir(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../.cache/sa-engine/cards/cardsfolder"
    ));
    let mut game = Game::new(decks.len(), seed);
    game.set_commander_rules(CommanderRules::COMMANDER);
    for (i, deck) in decks.iter().enumerate() {
        let seat = PlayerId(i as _);
        if !(1..=2).contains(&deck.commanders.len())
            || deck.main.values().any(|&n| n == 0)
            || deck.main.values().map(|&n| usize::from(n)).sum::<usize>() + deck.commanders.len()
                != 100
        {
            return Err(format!(
                "seat {i}: expected 100 cards including 1 or 2 commanders and positive counts"
            )
            .into());
        }
        let mut lookup = |name: &str| db.get(name).map_err(|e| format!("seat {i}: {name}: {e}"));
        for name in &deck.commanders {
            game.add_commander(seat, lookup(name)?);
        }
        for (name, &count) in &deck.main {
            let card = lookup(name)?;
            for _ in 0..count {
                game.create_card(seat, card.clone(), Zone::Library);
            }
        }
    }
    game.set_card_library(Arc::new(CardLibrary::new(db)));
    let events = game.start(PlayerId(0), 7);
    Ok((game, events))
}

fn summary(game: &Game, seed: u64, steps: usize) -> Value {
    let decision = game.pending();
    let seat_count = game.players.len();
    let seats: Vec<_> = (0..seat_count)
        .map(|i| {
            let pid = PlayerId(i as u8);
            let p = game.player(pid);
            let commander_damage: Vec<_> = game
                .seat
                .commander_damage
                .iter()
                .filter(|(&(_, victim), &dmg)| victim == pid && dmg > 0)
                .map(|(&(cmd, _), &dmg)| {
                    json!({"commander": game.obj(cmd).card.name, "damage": dmg})
                })
                .collect();
            json!({
                "seat": i,
                "life": p.life,
                "hand": p.hand.len(),
                "library": p.library.len(),
                "lost": p.lost,
                "drew_from_empty": p.drew_from_empty,
                "poison": game.poison(pid),
                "commander_damage": commander_damage,
            })
        })
        .collect();
    json!({"seed":seed,"steps":steps,"turn":game.turn,"active":game.active,"seats":seats,
           "phase":game.step,"actor":decision.player(),"decision":decision,"winners":game.game_over})
}

fn prompt(game: &Game, seed: u64, steps: usize, events: &[Event]) -> Value {
    let mut state = summary(game, seed, steps);
    state["events"] = json!(events);
    let decision = game.pending();
    if let Some(actor) = decision.player() {
        let view = game.view_for(actor);
        match decision {
            Decision::Priority { .. } => state["legal_actions"] = json!(view.legal_actions),
            Decision::DeclareAttackers {
                candidates,
                defenders,
                ..
            } => {
                let mut attacks = Vec::new();
                for attacker in candidates {
                    for &defender in &defenders {
                        if game.can_attack(attacker, defender) {
                            attacks.push((attacker, defender));
                        }
                    }
                }
                state["attacks"] = json!(attacks);
            }
            Decision::DeclareBlockers {
                candidates,
                attackers,
                ..
            } => {
                let mut blocks = Vec::new();
                for blocker in candidates {
                    for &attacker in &attackers {
                        if game.can_block(blocker, attacker) {
                            blocks.push((blocker, attacker));
                        }
                    }
                }
                state["blocks"] = json!(blocks);
            }
            _ => {}
        }
        state["view"] = json!(view);
    }
    state
}

fn submit(game: &mut Game, line: &str) -> Result<Vec<Event>> {
    let actor = game.pending().player().ok_or("no pending player")?;
    if serde_json::from_str::<Value>(line)?["kind"] == "concede" {
        return Ok(game.concede(actor).map_err(|e| format!("{e:?}"))?);
    }
    let action: Action = serde_json::from_str(line)?;
    Ok(game.submit(actor, action).map_err(|e| format!("{e:?}"))?)
}

const ENGINE_STACK_BYTES: usize = 64 * 1024 * 1024;

fn run() -> Result<()> {
    let args: Vec<_> = std::env::args().collect();
    if args.len() != 4 || !matches!(args[1].as_str(), "smoke" | "serve") {
        return Err("usage: cricket-engine smoke|serve DECKS.json SEED".into());
    }
    let seed = args[3].parse()?;
    let input = std::fs::read_to_string(&args[2])?;
    let decks: Vec<Deck> = serde_json::from_str(input.trim_start_matches('\u{feff}'))?;
    let (mut game, mut events) = start(&decks, seed)?;
    if args[1] == "smoke" {
        let before = game.pending();
        let (actor, action) = default_answer(&game).ok_or("missing first action")?;
        game.submit(actor, action.clone())
            .map_err(|e| format!("{e:?}"))?;
        let mut result = summary(&game, seed, 1);
        result["first_decision"] = json!(before);
        result["submitted"] = json!(action);
        println!("{result}");
        return Ok(());
    }
    let mut steps = 0;
    let mut lines = io::stdin().lock().lines();
    loop {
        println!("{}", prompt(&game, seed, steps, &events));
        io::stdout().flush()?;
        if game.game_over.is_some() {
            break;
        }
        if game.pending().player().is_none() {
            return Err("missing actor in nonterminal game".into());
        }
        loop {
            let Some(line) = lines.next() else {
                return Ok(());
            };
            match submit(&mut game, &line?) {
                Ok(next_events) => {
                    events = next_events;
                    steps += 1;
                    break;
                }
                Err(e) => {
                    println!("{}", json!({"error":e.to_string(),"steps":steps}));
                    io::stdout().flush()?;
                }
            }
        }
    }
    Ok(())
}

fn main() -> Result<()> {
    // Windows MSVC reserves only 1 MiB for the main thread stack by default,
    // which unoptimized SA-engine legal_actions / Game::clone frames exceed on large boards.
    let handle = std::thread::Builder::new()
        .name("cricket-engine".into())
        .stack_size(ENGINE_STACK_BYTES)
        .spawn(|| run().map_err(|e| e.to_string()))?;
    match handle.join() {
        Ok(Ok(())) => Ok(()),
        Ok(Err(msg)) => Err(msg.into()),
        Err(payload) => std::panic::resume_unwind(payload),
    }
}
