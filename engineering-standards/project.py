#!/usr/bin/env python3
"""Kararlardan proje kurulumu, doğrulanmış hedef sırası ve otomatik düzeltme."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
from pathlib import Path
import secrets
import sys
import time

import clean_session
import goal
import lifecycle as life
import owner_words
import plan_files
from hook_runtime import verify_runtime_module

for module in ("project", "project_plan", "project_inputs", "project_runtime", "project_repairs", "project_policy",
               "project_workers", "project_escalation", "project_orchestrator", "project_research", "workers", "clean_session", "owner_words", "usage_limits", "plan_files", "project_review", "project_modules",
               "project_angles", "project_shape", "project_angle_review", "project_words_review", "project_versions", "project_map", "project_day",
               "project_loop_git", "project_loop_copy", "project_loop_audit", "project_loop_work", "project_loops"):
    verify_runtime_module(Path(__file__).resolve().parent, module)

from project_inputs import (FEEDBACK_CRITERION, RESEARCH_CRITERION, accepted_understanding, begin_understanding, changed_outside, check_feedback, close_understanding,
                            deciding, existing_files, feedback_name, note_feedback, prepare_inputs, refuse_missing, remember, require_understanding, same_decisions, save_feedback_text, spoken, understanding_gap, use_understanding, verify_existing)
from project_policy import proposals
from project_plan import (CHECK_ERROR, MAP, OWNER_QUESTION, QUEUE, STALE_DECISIONS, StaleDecisions,
                          check, decision_rows, record_paths, registry, round_summary)
from project_escalation import AGENTS, ORCHESTRATORS
import project_loops
import project_shape
from project_day import hand_over, unlived
from project_versions import accept, open_update, refuse_half_way, roll_back, summary, way_back
from project_words_review import replan_unread, unread_plan
from project_review import MODES
from project_runtime import (drive, load, ready_summary, restore_publish, retire_parked_jobs, snapshot,
                             setup_review_evidence, stop_status, store)


def check_command(repo, lifecycle_check=False, state=None):
    try:
        if state is not None and state["original_files"] is not None:
            verify_existing(repo, state["original_files"])
        rows, _, opened, found, intake, _ = check(repo, state=state)
        opened = unlived(rows, opened, state)
        proposals(registry(repo))
        if state is not None and state["inputs"] and not same_decisions(decision_rows(repo), state):
            raise ValueError("Kurulumda kaydedilen karar kaydı değiştirildi. revise gerekir.")
        if not lifecycle_check and intake.keys() - found.keys():
            raise ValueError("Bağlı düzeltme hedefi bekleyen bulgu: " + ", ".join(
                sorted(intake.keys() - found.keys())))
    except StaleDecisions as exc:
        print(str(exc), file=sys.stderr)
        return STALE_DECISIONS
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return CHECK_ERROR
    blocking = [name for name, row in opened.items() if row["engelleyici"]]
    if blocking:
        print(f"Kullanıcıya soru var. {record_paths(repo)['sorular']}: " + ", ".join(blocking))
        if not lifecycle_check:
            return OWNER_QUESTION
    print("Proje sözleşmesi geçerli.")
    return 0


@contextmanager
def engine_lock(root, repo):
    lock = goal.lock(root, repo)
    try:
        lock.__enter__()
    except (PermissionError, BlockingIOError) as exc:
        raise OSError("Motor şu an çalışıyor; bitince yeniden dene.") from exc
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def engine_runs(root, repo):
    try:
        with engine_lock(root, repo):
            return False
    except OSError:
        return True


def start_time(text):
    """The next moment the clock shows this time."""
    now = datetime.now()
    moment = datetime.combine(now.date(), datetime.strptime(text, "%H:%M").time())
    return moment if moment > now else moment + timedelta(days=1)


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init")
    init.add_argument("--decisions", type=Path, nargs="+", required=True)
    init.add_argument("--reviewer", type=Path, help="Bağımsız inceleyici executable veya adaptörü")
    revise = commands.add_parser("revise")
    feedback = revise.add_mutually_exclusive_group(required=True)
    feedback.add_argument("--feedback", type=Path, nargs="+", metavar="DOSYA")
    feedback.add_argument("--feedback-text")
    runner = commands.add_parser("run")
    for command in (init, runner, revise):
        required = command is not revise
        who = command.add_mutually_exclusive_group()
        who.add_argument("--orchestrator", choices=ORCHESTRATORS,
                         help="Projeyi bölen ve her işi yapanı seçen tek model. Seçim yoksa opus")
        who.add_argument("--harness", choices=goal.HARNESSES, help="Bütün projeyi tek araçla yürüt")
        command.add_argument("--executable", help="Native harness çalıştırılabilir dosyası")
        command.add_argument("--minutes", type=int, required=required)
        command.add_argument("--confirm-idle", action="store_true")
        command.add_argument("--at", type=start_time, metavar="SS:DD",
                             help="Bu saatte başla; bilgisayar açık ve uyanık kalmalı")
        command.add_argument("--workers", action=argparse.BooleanOptionalAction, default=None,
                             help="Kolay ve orta işlerin taslağını ücretsiz modeller yazar; varsayılan açık, müşteri "
                                  "projesinde kapalı. Proje içeriği dış sağlayıcılara gider. Seçim korunur")
        command.add_argument("--review-mode", choices=MODES,
                             help="Bağımsız denetçiye giden işler: hiçbiri, ekran ve hassas işler ile son denetim "
                                  "(varsayılan orta), hepsi. Seçim korunur")
        command.add_argument("--research", action=argparse.BooleanOptionalAction, default=None,
                             help="Plandan önce ayrı bir ajan açık kaynak çözümleri araştırır; plan onun haritası olmadan kabul edilmez. Yeni projede açık, "
                                  "önceden kurulmuş projede kapalı. Seçim korunur")
    loop = commands.add_parser("loop", help="Beğenilen ürünü son kullanıma hazırlayan döngü: ayrı denetimler, tek işçi, yeniden "
                                            "denetim; bulgu kalmayınca kendiliğinden biter. Kesilirse aynı komut sürdürür; --close olduğu yerde kapatır")
    loop.add_argument("profile", metavar="profil", nargs="?", help="loop-profiles.json içindeki ad: guvenlik, temiz-kod")
    loop.add_argument("--minutes", type=int, help="Döngüyü başlatırken ve sürdürürken gerekli")
    loop.add_argument("--close", action="store_true", help="Açık döngüyü kapat; tutan düzeltmeler kalır, kopya silinir")
    loop.set_defaults(at=None)
    commands.add_parser("status")
    commands.add_parser("plan", help="PLAN.md ve iş dosyalarından motorun kayıtlarını üret")
    reply = commands.add_parser("answer", help="Kullanıcının açık bir soruya verdiği yanıtı yerine yaz ve planı yenile")
    reply.add_argument("question", metavar="kimlik", help="Sorunun kimliği; status çıktısındaki acik_sorular")
    reply.add_argument("said", metavar="yanıt", help="Kullanıcının seçtiği seçeneğin adı")
    hand_over = commands.add_parser("delegate", help="Kullanıcı söyledi: bu projede işleyişi deneyen durakları ('bakis: gun') onun yerine "
                                                     "motorun görevlisi yaşasın. Yön ve beğeni soruları kullanıcıda kalır")
    hand_over.add_argument("--stop", action="store_true", help="Devri geri al; motor yine kullanıcıya sorar")
    told = commands.add_parser("told", help="Biten ürün kullanıcıya anlatıldı; onun cevabıyla kapat")
    told.add_argument("--answer", required=True, help="Kullanıcının anlatımdan sonra yazdığı söz, aynen")
    told.add_argument("--label", nargs=3, action="append", default=[], metavar=("ETİKET", "EKRAN", "SÖZ"),
                      help="Bir ekran ya da ana akış için onun verdiği etiket (" + ", ".join(owner_words.FIT)
                           + ") ve bunu söylediği sözü, aynen. Her ekran için bir kez; istemezse hiç yazılmaz")
    for name, meaning in (("accept", "Kullanıcı eski ve yeniyi yan yana gördü ve güncellemenin tamamına tamam dedi"),
                          ("rollback", "Kullanıcı eskiye dönmeyi istedi: bitmiş ya da yarım güncellemenin tamamını geri al")):
        decision = commands.add_parser(name, help=meaning)
        decision.add_argument("--answer", required=True, help="Kullanıcının karşılaştırmadan sonra yazdığı son mesajın tamamı, aynen")
    decision.add_argument("--confirm-idle", action="store_true", help="Yarım kalan oturumun kapandığı doğrulandı")
    understand = commands.add_parser("understand", help="Kurulumdan önce kullanıcıyı anlama adımları: "
                                                        "geri anlatım ve onay, tahmin sınavı, örnek")
    moves = understand.add_subparsers(dest="move", required=True)
    begin = moves.add_parser("begin", help="Kullanıcıya anlatmadan veya sormadan hemen önce")
    begin.add_argument("--step", choices=("anlatim", "tahmin", "ornek"), required=True)
    begin.add_argument("--decisions", type=Path, nargs="+", help="Karar belgeleri; ornek dışında zorunlu")
    begin.add_argument("--conversation", type=Path, metavar="KLASÖR",
                       help="Kullanıcıyla konuşulan oturumun açıldığı klasör; verilmezse proje klasörü")
    close = moves.add_parser("close", help="Kullanıcı cevap verince")
    close.add_argument("--step", choices=("anlatim", "tahmin", "ornek"), required=True)
    proof = close.add_mutually_exclusive_group(required=True)
    proof.add_argument("--answer", help="Kullanıcının adım başladıktan sonra yazdığı son mesajın tamamı, aynen")
    proof.add_argument("--files", type=Path, nargs="+", help="Proje içindeki örnek dosyaları; yalnız ornek adımı")
    check_parser = commands.add_parser("check")
    check_parser.add_argument("--lifecycle", action="store_true",
                              help="Sözleşmeyi kontrol et, bekleyen ürün sorularını ve bulgu alımını bildir")
    return cli


def run_loop(root, repo, state, args, started):
    if args.close:
        print(project_loops.close(root, repo, state))
        return 0
    status, reason, ended = project_loops.start(root, repo, state, args.profile, started + args.minutes * 60)
    if ended is None:
        print("Döngü duraklatıldı: " if status == "paused" else "Döngü durdu: ", reason, sep="")
        return 0 if status == "paused" else CHECK_ERROR
    print(project_loops.summary(state, ended))
    if any(row["durum"] == project_loops.ASKED for row in ended["bulgular"].values()):
        return OWNER_QUESTION
    return CHECK_ERROR if ended["sonuc"] != "temiz" or project_loops.unmended(ended) else 0


def execute(root, repo, args, started):
    if args.action == "check":
        return check_command(repo, args.lifecycle, load(root, repo))
    if args.action == "plan":
        state = load(root, repo)
        project_loops.refuse_open(state)
        print("Plan kayıtları üretildi: " + ", ".join(plan_files.compile_plan(repo, state)))
        return check_command(repo, True, state)
    if args.action == "status":
        state = load(root, repo)
        if state["last"]["status"] == "running" and not engine_runs(root, repo):
            state["last"] = {"status": "interrupted", "reason": "Koşu yarıda kesildi; project.py run ile sürdür."}
        print(json.dumps(snapshot(repo, state), ensure_ascii=True, indent=2))
        print(owner_words.round_note(root, repo), end="", file=sys.stderr)
        if not state["plan"] and not state["setup"]:
            print(understanding_gap(root, repo, state), end="", file=sys.stderr)
        return 0
    goal.check_controller_entry()
    if args.action == "delegate":
        with engine_lock(root, repo):
            state = load(root, repo)
            state["gun_devri"] = not args.stop
            # Said once more, the days that could not be lived are tried again.
            state["yasanan"] = {key: row for key, row in state.get("yasanan", {}).items() if "olmadi" not in row}
            store(root, repo, state)
            try:  # What the plan can say now is only told; the owner's word stands without it.
                missing = "" if args.stop else hand_over(repo, state)
                store(root, repo, state)
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                missing = f"Devir kaydedildi, ama plan şu an okunamadı; hangi durağın devredilebileceği söylenemiyor: {exc}"
        print("Devir geri alındı; motor her durakta kullanıcıya sorar." if args.stop else
              "Bu projede günü motorun görevlisi yaşar ve bulgu yazar. İlk bakış, yön ve beğeni soruları yine kullanıcıya sorulur. "
              "project.py run --minutes <N> ile sürdür." + (f"\n{missing}" if missing else ""))
        return 0
    if args.action == "answer":
        with engine_lock(root, repo):
            state = load(root, repo)
            project_loops.refuse_open(state)
            restore_publish(root, repo, state)
            waiting = plan_files.answer(repo, args.question, args.said, state)
            if not waiting and state["last"] == {"status": "owner_question", "reason": state["paths"].get("sorular")}:
                state["last"] = {"status": "pending", "reason": "Yanıt alındı; project.py run ile sürdür."}
                store(root, repo, state)
        print(f"Yanıt yazıldı: {args.question} = {args.said}. " + (
            "Hâlâ cevap bekleyen: " + ", ".join(waiting) if waiting else "Şimdi project.py run --minutes <N> ile sürdür."))
        return 0
    if args.action == "told":
        if args.label:
            with engine_lock(root, repo):
                state = load(root, repo)
                fit = owner_words.close_round(root, repo, args.answer, args.label)
                # Labels given again for the same product replace the earlier ones.
                state["uyum"] = [*(row for row in state.get("uyum", []) if row["surum"] != fit["surum"]), fit]
                store(root, repo, state)
            print("Uyum: " + ", ".join(f"{label} {count}" for label, count in fit["sayilar"].items()))
        else:
            owner_words.close_round(root, repo, args.answer)
        print("Ürün anlatıldı ve kullanıcı cevap verdi.")
        return 0
    if args.action in ("accept", "rollback"):
        with engine_lock(root, repo):
            state = load(root, repo)
            project_loops.refuse_open(state)
            if args.action == "accept":
                restore_publish(root, repo, state)
                accept(root, repo, state, args.answer, store)
                print("Kullanıcı güncellemeyi onayladı.\n" + ready_summary(repo, load(root, repo)))
                return 0
            print(roll_back(root, repo, state, args.answer, store, args.confirm_idle))
        return check_command(repo, True, load(root, repo))
    if args.action == "understand":
        if args.move == "begin":
            absent = begin_understanding(root, repo, args.step, args.decisions, args.conversation)
            print(f"{args.step} adımı başladı. Şimdi kullanıcıya anlat veya sor.")
            if args.step == "anlatim":
                print("Karar belgesindeki Şekil bölümünü anlat; onayı bölümün şu anki hâli için geçerli olur.")
            if absent:
                print("Bu işte yok denen açılar: " + ", ".join(absent) + ". Geri anlatımda bunları nedenleriyle kullanıcıya söyle; "
                      "fark etmeden bir açı atlanmış olmasın.")
        else:
            level = close_understanding(root, repo, args.step, args.answer, args.files)
            print(f"{args.step} adımı " + {
                None: "kapandı.", "kesin": "kesin onayla kapandı.",
                "yarim": "yarım onayla kapandı: iş yalnız prototipe kadar ilerler, konu orada kullanıcıya yeniden gösterilir. "
                         "Kesin onay için kullanıcının son mesajı, alıntısız ve tek başına şu olmalı: "
                         + " veya ".join(f'"{text}"' for text in owner_words.FULL_APPROVAL)}[level])
        return 0
    if args.action == "loop" and (args.profile or args.minutes is not None if args.close else not args.profile or args.minutes is None):
        raise ValueError("Döngüyü başlatmak ya da sürdürmek için: loop <profil> --minutes <N>. Kapatmak için yalnız: loop --close")
    if args.minutes is not None and args.minutes <= 0:
        raise ValueError("Pozitif süre bütçesi gerekli")
    if args.at:
        waiting = load(root, repo)
        single = args.harness or (None if args.orchestrator or waiting.get("orchestrator") else waiting["harness"])
        clean_session.require_trusts(repo, [single] if single else ["claude", "codex"])  # An orchestrator works with both.
        if args.action == "init" and not waiting["plan"] and not waiting["setup"]:  # Nobody can answer at the start time.
            if args.research is not None:
                with engine_lock(root, repo):
                    store(root, repo, {**load(root, repo), "research": args.research})
            require_understanding(root, repo, waiting, args.decisions)
        print("Başlama saati bekleniyor:", args.at.strftime("%d.%m %H:%M"), flush=True)
        while (left := (args.at - datetime.now()).total_seconds()) > 0:
            time.sleep(min(30, left))
        started = time.monotonic()
    if args.action in ("init", "run") or args.action == "loop" and not args.close:  # Closing shares nothing.
        sync = life.assurance.synchronize(life.vault_path(), preflight=True)
        if sync["status"] != "synced" and not sync.get("untracked_notes_only"):
            raise ValueError("Hafıza eşitlemesi başarısız. Hafıza deposunun origin adresini, main dalını "
                             "ve özel depoya Git/GitHub erişimini doğrulayın. Yerel değişiklikleri "
                             "koruyarak bildirilen sorunu giderip aynı komutu yeniden çalıştırın. "
                             + sync.get("reason", "Makbuz eksik"))
    with engine_lock(root, repo):
        state = load(root, repo)
        refuse_half_way(state)
        restore_publish(root, repo, state)
        if args.action == "loop":
            return run_loop(root, repo, state, args, started)
        project_loops.refuse_open(state)
        if args.orchestrator or args.harness or not state["harness"]:
            state["orchestrator"] = None if args.harness else args.orchestrator or ORCHESTRATORS[0]
        chosen = state.get("orchestrator")
        harness = AGENTS[chosen][0] if chosen else args.harness or state["harness"]
        budget = args.minutes * 60 if args.minutes is not None else state["remaining_seconds"]
        deadline = started + budget
        pending = state["setup"]
        if state["original_files"] is not None:
            try:
                verify_existing(repo, state["original_files"])
            except (ValueError, OSError) as exc:
                print(json.dumps(stop_status(root, repo, state, deadline, "blocked", str(exc))))
                return CHECK_ERROR
        if args.workers is not None:
            state["workers"] = args.workers
        if args.review_mode:
            state["review_mode"] = args.review_mode
            store(root, repo, state)  # A run that stops early must not lose the user's choice.
        if args.research is not None:
            state["research"] = args.research
            if pending and not args.research:
                pending["arastirma_kapandi"] = True  # Switching it on again reaches the next planning turn.
            store(root, repo, state)
        elif args.action == "init" and not state["plan"] and not pending:
            state.setdefault("research", True)
        if args.executable:
            state.setdefault("executables", {})[harness] = args.executable
        if args.action == "init":
            if state["plan"] or (pending and pending["action"] != "init"):
                raise ValueError("Proje daha önce kurulmuş. Geri bildirim için revise kullan.")
            if not pending:
                require_understanding(root, repo, state, args.decisions)
                state.update(accepted_understanding(root, repo))
                store(root, repo, state)
                use_understanding(root, repo)
            if state["original_files"] is None:
                baseline = existing_files(repo)
                if any(name.casefold() == QUEUE.casefold() for name in baseline):
                    raise ValueError(f"Mevcut proje kayıt dosyası korunuyor: {QUEUE}")
                baseline.pop(MAP, None)  # The engine's own file: Git may bring it here without the sources it shows.
                state["original_files"] = baseline
                store(root, repo, state)
            definition = prepare_inputs(repo, "init", args.decisions, half=state.get("yarim_onay"),
                                        # A setup that has started keeps its own text; the engine follows the new choice.
                                        research=RESEARCH_CRITERION in pending["definition"]["acceptance_criteria"]
                                        if pending else state["research"])
        elif args.action == "revise":
            unread = unread_plan(root, repo, state)
            if not state["plan"] and not unread:
                raise ValueError("Geri bildirimden önce kurulumu tamamla")
            if pending and not unread:
                raise ValueError("Bekleyen revizyon var. run ile sürdür.")
            if state.get("research") and registry(repo).get("plan_ozeti") is None:
                raise ValueError("Bu proje eski plan biçiminde; planlamada araştırma onda denetlenemez. Aynı revise komutunu "
                                 "--no-research ile çalıştır.")
            rows = decision_rows(repo, verify=False)
            check_feedback(repo, rows, args.feedback or [])
            retire_parked_jobs(root, repo, state)
            open_update(root, repo, state)  # After the jobs are retired: what is kept must not name a goal that is gone.
            state.pop("replanned_at", None)  # The owner's new input earns a new plan.
            refuse_missing(repo, state)
            if not deciding(state):  # An open turn remembers every text itself.
                changed = changed_outside(repo, state, rows, [path.resolve() for path in args.feedback or ()])
                state["tur_disi"] = changed
                if changed:
                    print(f"Tur dışında değişmiş karar belgesi bu hâliyle alındı: {', '.join(changed)}. Sen değiştirmediysen "
                          "tur bitince belgeyi düzeltip `revise --feedback <o belge>` ile ver.", flush=True)
            given = args.feedback or [save_feedback_text(repo, args.feedback_text)]
            for path in given:
                note_feedback(repo, state, rows, path.resolve())
            store(root, repo, state)  # The records change next; a stop in between must not forget whose words these are.
            definition = prepare_inputs(repo, "revise", given, research=state.get("research"), raw=state.get("tepkiler", []),
                                        compare=(state.get("guncelleme") or {}).get("eski"))
            names = [feedback_name(repo, decision_rows(repo), path.resolve()) for path in given]
            if unread:  # The same planning goal goes on with the owner's new words.
                replan_unread(root, repo, state, unread, names, store)
                definition = pending["definition"]
        else:
            if not pending and not state["plan"]:
                raise ValueError("Önce init ile bir proje başlat")
            definition = None
        if definition is not None:
            if pending and pending["definition"] != definition:
                raise ValueError("Bekleyen kurulumun girdileri değiştirilemez")
            reviewer = str(args.reviewer.absolute()) if args.action == "init" and args.reviewer else None
            setup = pending or {"action": args.action, "definition": definition}
            if not pending and FEEDBACK_CRITERION in definition["acceptance_criteria"]:
                setup["kararlar"] = remember(repo, state, decision_rows(repo))
                setup["soz_dosyalari"] = spoken(root, repo)
                setup["tepkiler"] = [row["path"] for row in setup["kararlar"] if row["ham"] and row["path"] in names]
            if "owner_call" not in setup or (reviewer is not None and reviewer != setup.get("reviewer")):
                setup["owner_call"] = {"id": secrets.token_hex(16), "action": args.action,
                                       "harness": harness, "orchestrator": chosen, "minutes": args.minutes,
                                       "inputs_sha256": goal.json_hash(decision_rows(repo))}
            if reviewer is not None:
                setup["reviewer"] = reviewer
            state.update(setup=setup, harness=harness, inputs=goal.json_hash(decision_rows(repo)))
            store(root, repo, state)
        if budget <= 0:
            result = stop_status(root, repo, state, deadline, "budget_exhausted",
                                 "Bekleyen işi run --minutes N ile başlat")
        else:
            result = drive(root, repo, state, harness, deadline, confirm_idle=args.confirm_idle,
                           owner_action=args.action)
        print(json.dumps(result, ensure_ascii=True))
        if result["status"] == "blocked":
            print(result["reason"])  # The record above escapes every Turkish letter.
        if result["status"] == "ready":
            print(ready_summary(repo, load(root, repo)))
            project_shape.owe_round(root, repo, load(root, repo)["release_version"])
        if result["status"] == "owner_question":
            state = load(root, repo)
            if update := summary(root, repo, state):
                project_shape.owe_round(root, repo, state["release_version"])  # Its answer is looked for in what they write from now on.
            print(update or round_summary(repo, state))
        if result["status"] in ("ready", "owner_question") and (note := owner_words.shape_note(root, repo)):
            print(note)
        if hint := way_back(root, repo, load(root, repo)):
            print(hint)
        if result["status"] == "owner_question":
            return OWNER_QUESTION
        return 0 if result["status"] in ("ready", "paused") else CHECK_ERROR


def main(argv=None):
    goal.configure_cli_output()
    cli = parser()
    args = cli.parse_args(argv)
    started = time.monotonic()
    try:
        try:
            repo = life.project(Path.cwd())
        except ValueError as exc:
            if args.action == "loop" and args.close and (found := project_loops.folder_of(Path.cwd())):
                return execute(life.ROOT, found, args, started)
            raise ValueError(f"{Path.cwd()} git deposu olarak açılamadı. Komutu proje klasöründe çalıştır; yeni klasörde önce "
                             f"`git init` gerekir. ({exc})") from exc
        return execute(life.ROOT, repo, args, started)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        cli.exit(CHECK_ERROR, f"Hata: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
