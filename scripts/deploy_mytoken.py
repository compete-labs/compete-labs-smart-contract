import os
from pathlib import Path

import click
import requests
from ape import accounts, networks, project
from dotenv import load_dotenv, set_key
from eth_abi import encode

load_dotenv()


DEFAULT_RPC_URL = "https://galleon-testnet.igralabs.com:8545"


def get_rpc_url() -> str:
    """
    Get the RPC URL from the active provider if available,
    otherwise fallback to default Igra Galleon testnet RPC.
    """
    if networks.active_provider and getattr(networks.active_provider, "uri", None):
        return networks.active_provider.uri
    return DEFAULT_RPC_URL


def update_env(token_address: str):
    env_path = str(Path(project.path) / ".env")

    set_key(
        env_path,
        "MYTOKEN_CONTRACT",
        token_address,
    )

    print("\nUpdated .env:")
    print(f"  MYTOKEN_CONTRACT={token_address}")


def rpc_request(
    method: str,
    params: list,
):
    """
    Send JSON-RPC request directly to Igra using the active provider's RPC URL.
    """

    payload = {
        "jsonrpc": "2.0",
        "method": method,
        "params": params,
        "id": 1,
    }

    response = requests.post(
        get_rpc_url(),
        json=payload,
        timeout=30,
    )

    response.raise_for_status()

    result = response.json()

    if "error" in result:
        raise RuntimeError(result["error"])

    if "result" not in result:
        raise RuntimeError(f"Unexpected RPC response: {result}")

    return result["result"]


def get_gas_price() -> int:
    """
    Get current gas price from Igra RPC.
    """

    result = rpc_request(
        "eth_gasPrice",
        [],
    )

    return int(
        result,
        16,
    )


def get_native_balance(
    address: str,
) -> int:
    """
    Get native token balance from Igra RPC.
    """

    result = rpc_request(
        "eth_getBalance",
        [
            address,
            "latest",
        ],
    )

    return int(
        result,
        16,
    )


def get_deployment_bytecode(
    contract,
) -> str:
    """
    Get contract creation/deployment bytecode.
    """

    bytecode = contract.contract_type.deployment_bytecode.bytecode

    if not bytecode:
        raise ValueError("MyToken deployment bytecode is empty.")

    # Ensure bytecode starts with 0x
    if not bytecode.startswith("0x"):
        bytecode = "0x" + bytecode

    return bytecode


def build_deployment_data(
    contract,
    initial_owner_address: str,
) -> str:
    """
    Build:

        deployment bytecode
        +
        ABI encoded constructor arguments

    MyToken constructor:

        constructor(
            address initialOwner
        )
    """

    bytecode = get_deployment_bytecode(contract)

    encoded_arguments = encode(
        ["address"],
        [initial_owner_address],
    )

    encoded_arguments_hex = encoded_arguments.hex()

    return bytecode + encoded_arguments_hex


def estimate_deployment_gas(
    contract,
    deployer_address: str,
    initial_owner_address: str,
) -> int:
    """
    Estimate deployment gas using:

        eth_estimateGas

    directly against Igra RPC.
    """

    deployment_data = build_deployment_data(
        contract=contract,
        initial_owner_address=initial_owner_address,
    )

    transaction = {
        "from": deployer_address,
        "data": deployment_data,
    }

    print("\nCalling Igra eth_estimateGas...")

    result = rpc_request(
        "eth_estimateGas",
        [
            transaction,
        ],
    )

    return int(
        result,
        16,
    )


def wei_to_token(
    value: int,
) -> float:
    """
    Convert Wei to native token (IKAS).

    Assumes 18 decimals.
    """

    return value / 10**18


def wei_to_gwei(
    value: int,
) -> float:
    """
    Convert Wei to Gwei.
    """

    return value / 10**9


@click.command()
@click.argument("deployer_account_name")
@click.option(
    "--owner",
    "initial_owner_address",
    default=None,
    help=(
        "Initial owner address "
        "(default: deployer account address)"
    ),
)
@click.option(
    "--network",
    help="Network specifier",
)
def cli(
    deployer_account_name,
    initial_owner_address,
    network,
):
    # ==========================================================
    # NETWORK
    # ==========================================================

    with networks.parse_network_choice(network) as provider:

        print(f"Active Network: " f"{provider.network.name}")

        print(f"Provider      : " f"{provider.name}")

        # ======================================================
        # DEPLOYER ACCOUNT
        # ======================================================

        try:
            account_deployer = accounts.load(deployer_account_name)

            try:
                account_deployer.set_autosign(
                    True,
                    passphrase="",
                )
            except Exception:
                pass

        except KeyError:
            print(
                f"Error: Deployer account "
                f"'{deployer_account_name}' "
                f"is not found in Ape."
            )
            return

        # ======================================================
        # INITIAL OWNER
        # ======================================================

        initial_owner_address = (
            initial_owner_address or account_deployer.address
        )

        # ======================================================
        # ACCOUNT INFORMATION
        # ======================================================

        print()

        print(f"Deployer Account : " f"{account_deployer.address}")

        print(f"Initial Owner    : " f"{initial_owner_address}")

        # ======================================================
        # BALANCE
        # ======================================================

        print()
        print("Checking deployer " "account balance...")

        try:
            balance = get_native_balance(account_deployer.address)

        except Exception as exc:
            print()
            print("Unable to get deployer balance:")
            print(f"  {exc}")
            return

        print()
        print("Deployer Balance")
        print("----------------------------------------")
        print(f"Balance Wei  : " f"{balance:,}")
        print(f"Balance IKAS : " f"{wei_to_token(balance):.12f}")

        # ======================================================
        # CONTRACT
        # ======================================================

        contract = project.MyToken

        # ======================================================
        # ESTIMATE GAS
        # ======================================================

        print()
        print("Estimating MyToken " "deployment gas...")

        try:
            gas_estimate = estimate_deployment_gas(
                contract=contract,
                deployer_address=(account_deployer.address),
                initial_owner_address=initial_owner_address,
            )

        except Exception as exc:
            print()
            print("Gas estimation failed:")
            print(f"  {exc}")
            print()
            print("Deployment has been cancelled.")
            return

        # ======================================================
        # GAS PRICE
        # ======================================================

        print()
        print("Getting current gas price...")

        try:
            gas_price = get_gas_price()

        except Exception as exc:
            print()
            print("Unable to get gas price:")
            print(f"  {exc}")
            print()
            print("Deployment has been cancelled.")
            return

        # ======================================================
        # ESTIMATED FEE
        # ======================================================

        estimated_fee_wei = gas_estimate * gas_price

        estimated_fee_token = wei_to_token(estimated_fee_wei)

        gas_price_gwei = wei_to_gwei(gas_price)

        # ======================================================
        # DISPLAY ESTIMATION
        # ======================================================

        print()
        print("========================================")
        print("Deployment Gas Estimation")
        print("========================================")

        print(f"Estimated Gas     : " f"{gas_estimate:,}")

        print(f"Gas Price         : " f"{gas_price_gwei:.6f} Gwei")

        print(f"Estimated Fee     : " f"{estimated_fee_token:.12f} IKAS")

        print(f"Estimated Fee Wei : " f"{estimated_fee_wei:,}")

        # ======================================================
        # BALANCE CHECK
        # ======================================================

        remaining_balance = balance - estimated_fee_wei

        print()
        print("Balance Check")
        print("----------------------------------------")

        print(f"Current Balance   : " f"{wei_to_token(balance):.12f} IKAS")

        print(f"Estimated Fee     : " f"{estimated_fee_token:.12f} IKAS")

        if remaining_balance >= 0:

            print(
                f"Remaining Balance : "
                f"{wei_to_token(remaining_balance):.12f} IKAS"
            )

        else:

            print(
                f"Shortfall         : "
                f"{wei_to_token(abs(remaining_balance)):.12f} IKAS"
            )

        # ======================================================
        # INSUFFICIENT BALANCE
        # ======================================================

        if balance < estimated_fee_wei:

            print()
            print("WARNING:")

            print("Insufficient balance " "for deployment.")

            print()
            print("Deployment has been cancelled.")


        # ======================================================
        # CONFIRM DEPLOYMENT
        # ======================================================

        print()
        print("The contract has NOT been " "deployed yet.")

        print(
            f"Maximum estimated deployment "
            f"cost: {estimated_fee_token:.12f} IKAS"
        )

        if not click.confirm("\nDo you want to continue " "with deployment?"):
            print("\nDeployment cancelled.")
            return

        # ======================================================
        # DEPLOY
        # ======================================================

        print()
        print("Deploying MyToken...")

        try:
            token_contract = contract.deploy(
                initial_owner_address,
                sender=account_deployer,
            )

        except Exception as exc:
            print()
            print("Deployment failed:")
            print(f"  {exc}")
            return

        # ======================================================
        # CONTRACT ADDRESS
        # ======================================================

        token_address = token_contract.address

        print()
        print("========================================")
        print("Deployment Successful")
        print("========================================")

        print(f"MyToken           : " f"{token_address}")

        # ======================================================
        # ACTUAL RECEIPT
        # ======================================================

        try:
            receipt = token_contract.creation_metadata.receipt

            print()
            print("Actual Transaction")

            print("----------------------------------------")

            print(f"Transaction Hash : " f"{receipt.txn_hash}")

            print(f"Gas Used         : " f"{receipt.gas_used:,}")

            try:
                actual_gas_price = receipt.gas_price

                actual_fee_wei = receipt.gas_used * actual_gas_price

                actual_fee_token = wei_to_token(actual_fee_wei)

                print(
                    f"Actual Gas Price : " f"{wei_to_gwei(actual_gas_price):.6f} Gwei"
                )

                print(f"Actual Gas Fee   : " f"{actual_fee_token:.12f} IKAS")

                print(f"Actual Fee Wei   : " f"{actual_fee_wei:,}")

            except Exception as exc:
                print("Warning: Unable to " "calculate actual gas fee:")
                print(f"  {exc}")

        except Exception as exc:
            print()
            print("Warning: Unable to retrieve " "deployment receipt:")
            print(f"  {exc}")

        # ======================================================
        # UPDATE ENV
        # ======================================================

        update_env(str(token_address))

        print()
        print("Deploy success!")


if __name__ == "__main__":
    cli()

