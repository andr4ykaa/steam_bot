import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.error
import urllib.request
from pathlib import Path


COUNTRY_CODES = """
ad ae af ag ai al am ao aq ar as at au aw ax az ba bb bd be bf bg bh bi bj bl bm bn bo bq br bs
bt bv bw by bz ca cc cd cf cg ch ci ck cl cm cn co cr cu cv cw cx cy cz de dj dk dm do dz ec ee
eg eh er es et fi fj fk fm fo fr ga gb gd ge gf gg gh gi gl gm gn gp gq gr gs gt gu gw gy hk hm
hn hr ht hu id ie il im in io iq ir is it je jm jo jp ke kg kh ki km kn kp kr kw ky kz la lb lc
li lk lr ls lt lu lv ly ma mc md me mf mg mh mk ml mm mn mo mp mq mr ms mt mu mv mw mx my mz na
nc ne nf ng ni nl no np nr nu nz om pa pe pf pg ph pk pl pm pn pr ps pt pw py qa re ro rs ru rw
sa sb sc sd se sg sh si sj sk sl sm sn so sr ss st sv sx sy sz tc td tf tg th tj tk tl tm tn to
tr tt tv tw tz ua ug um us uy uz va vc ve vg vi vn vu wf ws ye yt za zm zw
""".split()

STEAM_FLAG_URLS = [
    "https://community.fastly.steamstatic.com/public/images/countryflags/{code}.gif",
    "https://community.akamai.steamstatic.com/public/images/countryflags/{code}.gif",
]


def download_flag(code: str, output_dir: Path, force: bool = False, timeout: int = 4) -> bool:
    target = output_dir / f"{code}.gif"
    if target.exists() and not force:
        return True

    for template in STEAM_FLAG_URLS:
        url = template.format(code=code)
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 steam-bot-flag-cache"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    continue
                target.write_bytes(response.read())
                return True
        except urllib.error.HTTPError as e:
            if e.code != 404:
                print(f"{code}: {e}")
        except urllib.error.URLError as e:
            print(f"{code}: {e}")

    return False


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Download Steam country flag GIFs into src/resources/flags.")
    parser.add_argument("--force", action="store_true", help="Re-download flags even if files already exist.")
    parser.add_argument("--codes", nargs="*", help="Optional country codes to download, e.g. ru us de.")
    parser.add_argument("--workers", type=int, default=16, help="Parallel download workers.")
    parser.add_argument("--timeout", type=int, default=4, help="Request timeout per URL in seconds.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    root = Path(__file__).resolve().parents[1]
    output_dir = root / "src" / "resources" / "flags"
    output_dir.mkdir(parents=True, exist_ok=True)

    codes = [code.lower() for code in (args.codes or COUNTRY_CODES)]
    ok = 0
    missing = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = {
            executor.submit(download_flag, code, output_dir, args.force, args.timeout): code
            for code in codes
        }
        for index, future in enumerate(as_completed(futures), start=1):
            code = futures[future]
            if future.result():
                ok += 1
            else:
                missing.append(code)
            if index % 25 == 0 or index == len(codes):
                print(f"progress: {index}/{len(codes)}")

    print(f"saved/exists: {ok}")
    print(f"missing: {len(missing)}")
    if missing:
        print("missing codes:", " ".join(missing))
    print(f"output: {output_dir}")


if __name__ == "__main__":
    main()
