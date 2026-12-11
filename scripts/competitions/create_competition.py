#!/usr/bin/env python3
import json
import os
from datetime import datetime, timezone
from decimal import Decimal

import click
import requests
from ape import accounts, networks, project, Contract
from dotenv import load_dotenv
from eth_abi import encode as abi_encode
from eth_account import Account
from eth_account.messages import encode_defunct
from web3 import Web3

load_dotenv()

NATIVE_TOKEN = "0x0000000000000000000000000000000000000000"

ERC20_ABI = [
    {
        "constant": True,
        "inputs": [
            {"name": "_owner", "type": "address"},
            {"name": "_spender", "type": "address"},
        ],
        "name": "allowance",
        "outputs": [{"name": "", "type": "uint256"}],
        "payable": False,
        "stateMutability": "view",
        "type": "function",
    },
    {
        "constant": True,
        "inputs": [{"name": "_owner", "type": "address"}],
        "name": "balanceOf",
        "outputs": [{"name": "", "type": "uint256"}],
        "payable": False,
        "stateMutability": "view",
        "type": "function",
    },
    {
        "constant": True,
        "inputs": [],
        "name": "decimals",
        "outputs": [{"name": "", "type": "uint8"}],
        "payable": False,
        "stateMutability": "view",
        "type": "function",
    },
    {
        "constant": False,
        "inputs": [
            {"name": "_spender", "type": "address"},
            {"name": "_value", "type": "uint256"},
        ],
        "name": "approve",
        "outputs": [{"name": "", "type": "bool"}],
        "payable": False,
        "stateMutability": "nonpayable",
        "type": "function",
    },
]


upload_cache = {}


def upload_file_to_kubo_ipfs(file_path: str, endpoint: str = None) -> str:
    abs_path = os.path.abspath(file_path)
    if abs_path in upload_cache:
        return upload_cache[abs_path]

    if endpoint is None:
        base_url = os.getenv("KUBO_API_URL", "http://localhost:5001").rstrip("/")
        endpoint = f"{base_url}/api/v0/add"

    if not os.path.exists(file_path):
        print(f"Warning: File '{file_path}' not found.")
        return ""

    filename = os.path.basename(file_path)
    with open(file_path, "rb") as f:
        files = {"file": (filename, f.read())}

    try:
        response = requests.post(endpoint, files=files, timeout=30)
        response.raise_for_status()
        result = response.json()
        cid = result.get("Hash")
        if cid:
            upload_cache[abs_path] = cid
            return cid
        raise ValueError(f"No Hash in Kubo response: {result}")
    except Exception as e:
        print(f"Warning: Failed to upload file '{file_path}' to Kubo IPFS ({endpoint}): {e}")
        return ""


def get_category_competition(title: str = "Ideathon") -> dict | None:
    """Query tabel category_competition (DB indexer) berdasarkan title.

    Mengembalikan dict {id, title} atau None jika tidak ditemukan / DB gagal.
    """
    database_url = os.getenv(
        "INDEXER_DATABASE_URL",
        "postgresql://postgres:1234567890@localhost:5432/compete-labs",
    )
    try:
        import psycopg2
        import psycopg2.extras

        with psycopg2.connect(database_url) as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, title
                    FROM category_competition
                    WHERE title = %s AND deleted_at IS NULL
                    LIMIT 1
                    """,
                    (title,),
                )
                row = cur.fetchone()
                return dict(row) if row else None
    except Exception as e:
        print(f"Warning: Failed to query category '{title}' from indexer DB: {e}")
        return None


def is_dummy_cid(val: str) -> bool:
    if not val or not isinstance(val, str):
        return True
    val = val.strip()
    if not val:
        return True
    if os.path.exists(val):
        return True
    if "CID" in val or "dummy" in val.lower() or val.startswith("QmDefault") or len(val) < 30:
        return True
    return False


def upload_to_kubo_ipfs(data: dict, endpoint: str = None) -> str:
    if endpoint is None:
        base_url = os.getenv("KUBO_API_URL", "http://localhost:5001").rstrip("/")
        endpoint = f"{base_url}/api/v0/add"

    json_bytes = json.dumps(data, indent=2).encode("utf-8")
    files = {"file": ("competition_metadata.json", json_bytes, "application/json")}

    try:
        response = requests.post(endpoint, files=files, timeout=10)
        response.raise_for_status()
        result = response.json()
        cid = result.get("Hash")
        if cid:
            return cid
        raise ValueError(f"No Hash in Kubo response: {result}")
    except Exception as e:
        print(f"Warning: Failed to upload to Kubo IPFS ({endpoint}): {e}")
        return ""


def cid_exists_on_kubo(cid: str) -> bool:
    """Cek apakah CID benar-benar tersedia di node Kubo lokal.

    Dipakai untuk membedakan CID asli (ter-pin) dari placeholder hardcoded
    yang terlihat valid namun tidak pernah di-upload (mis. dari example JSON).
    """
    if not cid or not isinstance(cid, str):
        return False
    cid = cid.strip()
    if cid.startswith("ipfs://"):
        cid = cid[7:]
    if not cid:
        return False

    base_url = os.getenv("KUBO_API_URL", "http://localhost:5001").rstrip("/")
    endpoint = f"{base_url}/api/v0/block/stat?arg={cid}"
    try:
        response = requests.post(endpoint, timeout=5)
        return response.status_code == 200
    except Exception:
        return False


def resolve_or_upload_file_cid(input_val: str, default_file_path: str, file_label: str) -> str:
    # 1) Jika berupa path file lokal, upload file tersebut.
    if input_val and os.path.exists(input_val):
        print(f"Uploading {file_label} file '{input_val}' to Kubo IPFS...")
        cid = upload_file_to_kubo_ipfs(input_val)
        if cid:
            print(f"Uploaded {file_label} CID: {cid}")
            return cid

    # 2) Jika CID valid dan benar-benar tersedia di IPFS, pakai apa adanya.
    if not is_dummy_cid(input_val) and cid_exists_on_kubo(input_val):
        return input_val

    # 3) Selebihnya (dummy / placeholder yang tidak ada), upload file default.
    if not is_dummy_cid(input_val):
        print(
            f"Warning: {file_label} CID '{input_val}' is not available on IPFS; "
            "uploading default file instead."
        )

    if os.path.exists(default_file_path):
        print(f"Uploading default {file_label} file ({os.path.basename(default_file_path)}) to Kubo IPFS...")
        cid = upload_file_to_kubo_ipfs(default_file_path)
        if cid:
            print(f"Uploaded {file_label} CID: {cid}")
            return cid
        print(f"Warning: Failed to upload default {file_label} file to Kubo IPFS.")
    else:
        print(f"Warning: Default {file_label} file not found at '{default_file_path}'.")

    return input_val


def normalize_cases(raw) -> list[str]:
    """Normalize AI scoring cases (theme cases) into a list of strings."""
    cases: list[str] = []
    if not isinstance(raw, list):
        return cases
    for item in raw:
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            text = str(
                item.get("case")
                or item.get("title")
                or item.get("description")
                or ""
            ).strip()
        else:
            text = str(item).strip()
        if text:
            cases.append(text)
    return cases


def normalize_rubric_levels(raw) -> list[dict]:
    """Normalize rubric levels into [{level, criteria}] sorted from 0."""
    levels: list[dict] = []
    if isinstance(raw, dict):
        for key, value in raw.items():
            try:
                level = int(key)
            except (TypeError, ValueError):
                continue
            levels.append({"level": level, "criteria": str(value)})
    elif isinstance(raw, list):
        for index, item in enumerate(raw):
            if isinstance(item, dict):
                try:
                    level = int(item.get("level", index))
                except (TypeError, ValueError):
                    level = index
                criteria = str(
                    item.get("criteria") or item.get("description") or ""
                )
            else:
                level, criteria = index, str(item)
            levels.append({"level": level, "criteria": criteria})

    levels.sort(key=lambda item: item["level"])
    # Renumber sequentially from 0 so it matches the DB auto-increment.
    return [
        {"level": index, "criteria": item["criteria"]}
        for index, item in enumerate(levels)
    ]


def normalize_evaluation_criteria(raw) -> list[dict]:
    """Normalize AI scoring evaluation criteria for competition metadata."""
    criteria_list: list[dict] = []
    if not isinstance(raw, list):
        return criteria_list
    for item in raw:
        if not isinstance(item, dict):
            continue
        text = str(item.get("criteria") or item.get("name") or "").strip()
        if not text:
            continue
        weight = item.get("weight", "")
        weight = str(weight).strip() if weight is not None else ""
        instruction = str(
            item.get("instruction")
            or item.get("intruksi")
            or item.get("focus")
            or ""
        ).strip()
        rubric = normalize_rubric_levels(
            item.get("rubricLevels")
            or item.get("rubric_levels")
            or item.get("rubric")
        )
        criteria_list.append(
            {
                "criteria": text,
                "instruction": instruction,
                "weight": weight,
                "rubricLevels": rubric,
            }
        )
    return criteria_list


def get_token_decimals(token_address):
    if not token_address or token_address == NATIVE_TOKEN:
        return 18
    try:
        erc20 = Contract(token_address, abi=ERC20_ABI)
        return erc20.decimals()
    except Exception:
        return 18


@click.command()
@click.argument("account_name")
@click.argument("input_json", type=click.Path(exists=True))
@click.option("--contract", "contract_address", default=None, help="Contract address (default: COMPETITION_CONTRACT from .env)")
@click.option("--network", help="Network specifier")
@click.option(
    "--gas-limit",
    type=int,
    default=3_000_000,
    help="Explicit gas limit for createCompetition (skips eth_estimateGas; "
    "some RPCs like Ankr cap estimateGas far below the real requirement).",
)
def cli(account_name, input_json, contract_address, network, gas_limit):
    contract_address = contract_address or os.getenv("COMPETITION_CONTRACT")
    if not contract_address:
        print("Error: Contract address not provided and COMPETITION_CONTRACT not set in .env")
        return

    with networks.parse_network_choice(network) as provider:
        print(f"Active Network: {provider.network.name}")
        try:
            akun = accounts.load(account_name)
        except KeyError:
            print(f"Error: Account '{account_name}' is not found in Ape.")
            return

        token_symbol = provider.network.ecosystem.fee_token_symbol
        saldo_eth = akun.balance / 10**18

        print(f"Caller      : {akun.address}")
        print(f"Balance     : {saldo_eth} {token_symbol}")

        contract = project.CompetitionManager.at(contract_address)
        print(f"Contract    : {contract.address}")

        with open(input_json, "r") as f:
            data = json.load(f)

        competition = data["competition"]
        winners_data = data["winners"]
        platform_fee_id = competition.get("platformFeeId", 1)

        fee_data = contract.getPriceCompetitionFee(platform_fee_id)
        if fee_data.id == 0:
            print(f"Error: Fee option ID {platform_fee_id} does not exist in CompetitionManager.")
            return

        treasury_fee = fee_data.treasuryFee
        fee_token = fee_data.tokenAddress

        # Team-creation fee token & amount (digunakan oleh paymentCreateTeam).
        # Diambil dari konfigurasi kompetisi, BUKAN platform fee pembuatan kompetisi.
        competition_token = competition.get("tokenAddress", NATIVE_TOKEN)
        competition_fee_raw = competition.get("fee", 0)

        if not winners_data:
            print("Error: Competition must have at least one winner.")
            return

        first_prize_token = winners_data[0]["prizeToken"]
        for i, w in enumerate(winners_data):
            if w["prizeToken"] != first_prize_token:
                print(f"Error: Winner [{i}] prizeToken ({w['prizeToken']}) does not match first winner prizeToken ({first_prize_token}). All winners in a competition must use the same prize token.")
                return

        if not contract.isTokenListed(first_prize_token):
            print(f"Error: Prize token ({first_prize_token}) is not listed in CompetitionManager.")
            return
        if not contract.isTokenActive(first_prize_token):
            print(f"Error: Prize token ({first_prize_token}) is listed but deactivated in CompetitionManager.")
            return

        if not contract.isTokenListed(competition_token):
            print(f"Error: Competition team fee token ({competition_token}) is not listed in CompetitionManager.")
            return
        if not contract.isTokenActive(competition_token):
            print(f"Error: Competition team fee token ({competition_token}) is listed but deactivated in CompetitionManager.")
            return

        if fee_token == NATIVE_TOKEN:
            print("Fee Token     : Native Token")
        else:
            print(f"Fee Token     : {fee_token}")

        print(f"Fee Option ID : {platform_fee_id} (CID: {fee_data.cid})")
        print(f"Treasury Fee  : {treasury_fee / 10**18} ({treasury_fee} wei)")

        try:
            chain_now_ts = int(provider.chain.blocks.head.timestamp)
        except Exception:
            chain_now_ts = int(datetime.now(timezone.utc).timestamp())

        # Timeline schedule with 5 seconds step for each stage starting from chain_now_ts
        interval_seconds = 5
        reg_window = chain_now_ts + interval_seconds
        comp_window = reg_window + interval_seconds
        sub_deadline = comp_window + interval_seconds
        judging_review = sub_deadline + interval_seconds
        result_announcement = judging_review + interval_seconds
        prize_claim = result_announcement + interval_seconds

        org_setting = competition.get("organization", NATIVE_TOKEN)
        effective_org = akun.address if not org_setting or org_setting == NATIVE_TOKEN else org_setting
        formation_input = competition.get("formation", "1-3 member")
        format_input = competition.get("format", "Online")

        if formation_input not in ("1-3 member", "1-5 member"):
            print(f"Error: Formation '{formation_input}' is invalid. Valid options: '1-3 member' or '1-5 member'.")
            return

        SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
        DEFAULT_CERT_FILE = os.path.join(SCRIPT_DIR, "1600w-CzqD3cdSM08.webp")
        DEFAULT_GUIDEBOOK_FILE = os.path.join(SCRIPT_DIR, "2. Tugas Studi Kasus  Skema programmer-Dapur Ina Aina.pdf")

        # Resolve/upload competition certificate CID
        comp_cert_input = competition.get("certificateCID", "")
        comp_cert_cid = resolve_or_upload_file_cid(comp_cert_input, DEFAULT_CERT_FILE, "Competition Certificate")
        if comp_cert_cid:
            competition["certificateCID"] = comp_cert_cid

        # Resolve/upload competition guidebook CID
        guidebook_input = competition.get("guideBookCID", "")
        guidebook_cid = resolve_or_upload_file_cid(guidebook_input, DEFAULT_GUIDEBOOK_FILE, "Guidebook")
        if guidebook_cid:
            competition["guideBookCID"] = guidebook_cid

        # Resolve/upload winner certificate CIDs
        for i, w in enumerate(winners_data):
            w_cert_input = w.get("certificateCID", "")
            w_cert_cid = resolve_or_upload_file_cid(w_cert_input, DEFAULT_CERT_FILE, f"Winner #{i+1} Certificate")
            if w_cert_cid:
                w["certificateCID"] = w_cert_cid

        # Query kategori 'Ideathon' dari tabel category_competition (indexer DB)
        category_data = get_category_competition("Ideathon")
        if category_data:
            print(
                f"Category     : {category_data['title']} "
                f"(id: {category_data['id']}, dari category_competition)"
            )
            competition["category"] = category_data["id"]
            competition["categoryId"] = category_data["id"]
            competition["categoryTitle"] = category_data["title"]
        else:
            print(
                "Warning: Category 'Ideathon' not found in category_competition; "
                "using category from input JSON."
            )

        # AI scoring submission metadata (cases, evaluation criteria, rubric levels)
        ai_cases = normalize_cases(competition.get("cases"))
        ai_evaluation_criteria = normalize_evaluation_criteria(
            competition.get("evaluationCriteria")
            or competition.get("evaluation_criteria")
        )
        if ai_cases:
            print(f"AI Scoring Cases: {len(ai_cases)}")
        if ai_evaluation_criteria:
            print(
                "AI Scoring Evaluation Criteria: "
                f"{len(ai_evaluation_criteria)} criteria "
                f"({sum(len(c['rubricLevels']) for c in ai_evaluation_criteria)} rubric levels)"
            )

        # Collect off-chain attributes matching reference commit 62dcb3aede2516c5756f76648a7382cf9e80bd54
        metadata_payload = {
            "name": competition.get("name", ""),
            "category": competition.get("category", ""),
            "categoryId": competition.get("categoryId", ""),
            "category_id": competition.get("categoryId", ""),
            "categoryTitle": competition.get("categoryTitle", ""),
            "description": competition.get("description", ""),
            "requirements": competition.get("requirements", ""),
            "formation": formation_input,
            "format": format_input,
            "schedule": {
                "registrationWindow": reg_window,
                "competitionWindow": comp_window,
                "submissionDeadline": sub_deadline,
                "judgingReview": judging_review,
                "resultAnnouncement": result_announcement,
                "prizeCertificateClaim": prize_claim,
            },
            "certificateCID": competition.get("certificateCID", ""),
            "guideBookCID": competition.get("guideBookCID", ""),
            "winners": [
                {
                    "title": w.get("title", f"Winner #{i+1}"),
                    "prizeToken": w.get("prizeToken"),
                    "prizeAmount": w.get("prizeAmount"),
                    "certificateCID": w.get("certificateCID", ""),
                    "teamId": w.get("teamId", i + 1),
                }
                for i, w in enumerate(winners_data)
            ],
            # AI scoring submission (cases in array form)
            "cases": ai_cases,
            "evaluationCriteria": ai_evaluation_criteria,
        }

        comp_cid = competition.get("cid", "")
        if not comp_cid or any(k in competition for k in ["name", "category", "description", "requirements", "schedule", "guideBookCID", "format", "cases", "evaluationCriteria"]):
            print("\nUploading competition metadata to Kubo IPFS (http://localhost:5001/api/v0/add)...")
            uploaded_cid = upload_to_kubo_ipfs(metadata_payload)
            if uploaded_cid:
                comp_cid = uploaded_cid
                print(f"Uploaded Metadata CID: {comp_cid}")
            else:
                print("Warning: Kubo upload failed or returned empty Hash. Using fallback CID.")
                comp_cid = comp_cid or "QmDefaultCompetitionMetadataCID"

        prize_token_decimals = get_token_decimals(first_prize_token)
        fee_token_decimals = get_token_decimals(fee_token)
        competition_token_decimals = get_token_decimals(competition_token)

        def parse_prize_wei(val, decimals=18):
            # Gunakan Decimal agar tidak kehilangan presisi (float dapat
            # membulatkan nilai wei, mis. 0.1 token -> 99999999999999999).
            amount = Decimal(str(val))
            if amount >= Decimal(10) ** 9:
                # Sudah dalam satuan wei (integer besar).
                return int(amount)
            return int(amount * (Decimal(10) ** decimals))

        competition_fee_wei = (
            parse_prize_wei(competition_fee_raw, competition_token_decimals)
            if competition_fee_raw else 0
        )

        payment_input = (competition_token, competition_fee_wei)

        competition_input = (
            0,
            comp_cid,
            effective_org,
            competition.get("certificateCID", ""),
            payment_input,
        )

        winners_input = []
        for i, w in enumerate(winners_data):
            prize_amount_wei = parse_prize_wei(w["prizeAmount"], prize_token_decimals)
            if prize_amount_wei == 0:
                print(f"Error: Winner [{i}] prizeAmount must be greater than zero.")
                return
            winners_input.append((
                0,
                0,
                w["prizeToken"],
                prize_amount_wei,
                w.get("certificateCID", ""),
            ))

        private_key_signer = os.getenv("PRIVATE_KEY_SIGNER")
        if not private_key_signer:
            print("Error: PRIVATE_KEY_SIGNER is not set in .env")
            return

        signer_account = Account.from_key(private_key_signer)
        if hasattr(contract, "signerAddress"):
            contract_signer = contract.signerAddress()
            if signer_account.address.lower() != contract_signer.lower():
                print(
                    f"Error: Local signer ({signer_account.address}) does NOT match contract signer ({contract_signer})!"
                )
                return

        contract_checksum = Web3.to_checksum_address(contract.address)
        encoded_params = abi_encode(
            [
                "address",
                "(uint256,string,address,string,(address,uint256))",
                "(address,uint256)",
                "(uint256,uint256,address,uint256,string)[]",
                "uint256",
            ],
            [
                contract_checksum,
                competition_input,
                payment_input,
                winners_input,
                platform_fee_id,
            ],
        )
        msg_hash = Web3.keccak(encoded_params)
        signable_msg = encode_defunct(primitive=msg_hash)
        signed_msg = signer_account.sign_message(signable_msg)
        sig_hex = signed_msg.signature.hex()
        signature_formatted = sig_hex if sig_hex.startswith("0x") else f"0x{sig_hex}"

        claim_dt = datetime.fromtimestamp(prize_claim, tz=timezone.utc)

        print(f"\n{'='*50}")
        print("Competition Details & Schedule (5s Intervals)")
        print(f"{'='*50}")
        print(f"CID                     : ipfs://{comp_cid}")
        print(f"Formation               : {formation_input}")
        print(f"Format                  : {format_input}")
        print(f"Organization            : {effective_org}")
        print(f"Registration Window End : {datetime.fromtimestamp(reg_window, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} ({reg_window})")
        print(f"Competition Window End  : {datetime.fromtimestamp(comp_window, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} ({comp_window})")
        print(f"Submission Deadline     : {datetime.fromtimestamp(sub_deadline, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} ({sub_deadline})")
        print(f"Judging Review End      : {datetime.fromtimestamp(judging_review, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} ({judging_review})")
        print(f"Result Announcement     : {datetime.fromtimestamp(result_announcement, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} ({result_announcement})")
        print(f"Prize Certificate Claim : {claim_dt.strftime('%Y-%m-%d %H:%M:%S UTC')} ({prize_claim})")
        print(f"Certificate             : ipfs://{competition.get('certificateCID', '')}")
        print(f"Team Fee Token          : {'Native Token' if competition_token == NATIVE_TOKEN else competition_token}")
        print(f"Team Fee                : {competition_fee_wei / 10**competition_token_decimals} ({competition_fee_wei} wei)")

        print(f"\n{'='*50}")
        print(f"Winners ({len(winners_data)} total)")
        print(f"{'='*50}")
        for i, w in enumerate(winners_data):
            prize_amount_wei = parse_prize_wei(w["prizeAmount"], prize_token_decimals)
            w_title = w.get("title", f"Winner #{i+1}")
            print(f"  [{i}] {w_title}")
            print(f"    Prize Token : {'Native Token' if w['prizeToken'] == NATIVE_TOKEN else w['prizeToken']}")
            print(f"    Prize Amount: {prize_amount_wei / 10**prize_token_decimals} ({prize_amount_wei} wei)")
            print(f"    Certificate : ipfs://{w.get('certificateCID', '')}")
            print(f"    Team ID     : {w.get('teamId', i+1)}")

        print("\nCreating competition...")

        total_prize_amount = sum(parse_prize_wei(w["prizeAmount"], prize_token_decimals) for w in winners_data)
        required_native = 0
        if treasury_fee > 0 and fee_token == NATIVE_TOKEN:
            required_native += treasury_fee
        if first_prize_token == NATIVE_TOKEN:
            required_native += total_prize_amount

        # Estimasi biaya gas (max fee per gas * gas limit) agar balance
        # yang kurang terdeteksi sebelum tx dikirim, bukan saat send.
        try:
            max_fee_per_gas = provider.network.ecosystem.max_fee_per_gas or 0
        except Exception:
            max_fee_per_gas = 0
        estimated_gas_cost = gas_limit * max_fee_per_gas
        total_required_native = required_native + estimated_gas_cost
        if total_required_native > 0 and akun.balance < total_required_native:
            print(
                f"Error: Account {akun.address} has insufficient Native Token balance "
                f"({akun.balance / 10**18} ETH). Required: "
                f"{total_required_native / 10**18} ETH "
                f"(value {required_native / 10**18} + gas ~{estimated_gas_cost / 10**18} ETH)."
            )
            return

        tx_kwargs = {"sender": akun, "gas": gas_limit}
        if required_native > 0:
            tx_kwargs["value"] = required_native

        if treasury_fee > 0 and fee_token != NATIVE_TOKEN:
            treasury_address = contract.address
            erc20 = Contract(fee_token, abi=ERC20_ABI)
            fee_token_balance = erc20.balanceOf(effective_org)
            if fee_token_balance < treasury_fee:
                print(f"Error: Account {effective_org} has insufficient balance of Fee Token ({fee_token}). Balance: {fee_token_balance / 10**fee_token_decimals}, Required: {treasury_fee / 10**fee_token_decimals}.")
                return
            allowance = erc20.allowance(effective_org, treasury_address)
            if allowance < treasury_fee:
                if effective_org == akun.address:
                    print(f"\nApproving CompetitionManager to spend {treasury_fee} wei of fee token...")
                    erc20.approve(treasury_address, treasury_fee, sender=akun)
                else:
                    print(f"\nWarning: Fee token allowance for organization ({effective_org}) on CompetitionManager is insufficient.")

        if total_prize_amount > 0 and first_prize_token != NATIVE_TOKEN:
            treasury_prize_address = contract.address
            erc20_prize = Contract(first_prize_token, abi=ERC20_ABI)
            prize_token_balance = erc20_prize.balanceOf(effective_org)
            if prize_token_balance < total_prize_amount:
                print(f"Error: Account {effective_org} has insufficient balance of Prize Token ({first_prize_token}). Balance: {prize_token_balance / 10**prize_token_decimals}, Required: {total_prize_amount / 10**prize_token_decimals}.")
                return
            allowance_prize = erc20_prize.allowance(effective_org, treasury_prize_address)
            if allowance_prize < total_prize_amount:
                if effective_org == akun.address:
                    print(f"\nApproving CompetitionManager to spend {total_prize_amount} wei of prize token...")
                    erc20_prize.approve(treasury_prize_address, total_prize_amount, sender=akun)
                else:
                    print(f"\nWarning: Prize token allowance for organization ({effective_org}) on CompetitionManager is insufficient.")

        tx = contract.createCompetition(
            competition_input,
            payment_input,
            winners_input,
            platform_fee_id,
            signature_formatted,
            **tx_kwargs,
        )

        print(f"\nTX Hash        : {tx.txn_hash}")
        print("Create success!")

