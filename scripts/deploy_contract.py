import os

import click
from ape import accounts, networks, project
from dotenv import load_dotenv
from web3 import Web3

load_dotenv()


def update_env(competition_address: str):
    """
    Auto set / update COMPETITION_CONTRACT in the project .env file.
    """
    env_path = os.path.join(project.path, ".env")

    # Read existing .env content if exists
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r") as f:
            lines = f.readlines()

    # Update or append COMPETITION_CONTRACT
    updated = False
    new_lines = []
    for line in lines:
        if line.strip().startswith("COMPETITION_CONTRACT="):
            new_lines.append(f'COMPETITION_CONTRACT="{competition_address}"\n')
            updated = True
        else:
            new_lines.append(line)

    if not updated:
        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines.append("\n")
        new_lines.append(f'COMPETITION_CONTRACT="{competition_address}"\n')

    with open(env_path, "w") as f:
        f.writelines(new_lines)

    print(f"COMPETITION_CONTRACT : {competition_address}")
    print(f"Saved to             : {env_path}")


@click.command()
@click.option(
    "--network", default="bot_chain:bot_chain_test_net:node", help="Network specifier"
)
@click.argument("platform_account_name", default="platform")
@click.argument("signer_account_name", default="signer")
@click.argument("organization_account_name", default="organization")
@click.option(
    "--signer",
    "signer_address",
    default=None,
    help="Signer address (default: PUBLIC_KEY_SIGNER from .env or signer account address)",
)
@click.option(
    "--estimate-only",
    is_flag=True,
    help="Only estimate gas fee without deploying the contract",
)
def cli(
    network,
    platform_account_name,
    signer_account_name,
    organization_account_name,
    signer_address,
    estimate_only,
):
    with networks.parse_network_choice(network) as provider:
        currency = provider.network.ecosystem.fee_token_symbol

        # Load accounts using account aliases
        account_platform = accounts.load(platform_account_name)
        account_signer = accounts.load(signer_account_name)
        account_org = accounts.load(organization_account_name)

        balance = account_platform.balance
        signer_address = (
            signer_address or os.getenv("PUBLIC_KEY_SIGNER") or account_signer.address
        )

        # ==========================================================
        # SUMMARY
        # ==========================================================

        print("========================================")
        print("CompetitionManager Deployment")
        print("========================================")

        print(f"Network       : {provider.network.ecosystem.name} - {provider.network.name}")
        print(f"Chain ID      : {provider.chain_id}")
        print(f"Platform      : {account_platform.address} (alias: '{platform_account_name}')")
        print(f"Signer        : {signer_address} (alias: '{signer_account_name}')")
        print(f"Organization  : {account_org.address} (alias: '{organization_account_name}')")
        print(f"Balance       : {Web3.from_wei(balance, 'ether')} {currency}")

        # ==========================================================
        # GAS FEE ESTIMATION
        # ==========================================================

        # Prepare constructor transaction to estimate gas
        constructor_txn = project.CompetitionManager.constructor.serialize_transaction(
            account_platform.address,
            signer_address,
            sender=account_platform,
        )

        estimated_gas = provider.estimate_gas_cost(constructor_txn)
        gas_price = provider.gas_price or 0
        estimated_fee_wei = estimated_gas * gas_price
        estimated_fee_eth = Web3.from_wei(estimated_fee_wei, "ether")
        gas_price_gwei = Web3.from_wei(gas_price, "gwei")

        print()
        print("----------------------------------------")
        print("Gas Fee Estimation")
        print("----------------------------------------")
        print(f"Estimated Gas : {estimated_gas:,} units")
        print(f"Gas Price     : {gas_price_gwei} Gwei")
        print(f"Estimated Fee : ~{estimated_fee_eth} {currency}")
        print("----------------------------------------")

        if estimate_only:
            print("\nMode --estimate-only aktif: deployment dibatalkan.")
            return

        # ==========================================================
        # BALANCE CHECK
        # ==========================================================

        if balance < estimated_fee_wei:
            raise click.ClickException(
                f"Saldo tidak cukup untuk biaya deploy! "
                f"Diperlukan ~{estimated_fee_eth} {currency}, "
                f"saldo: {Web3.from_wei(balance, 'ether')} {currency}"
            )

        # ==========================================================
        # DEPLOY
        # ==========================================================

        print("\nDeploying CompetitionManager contract...")
        competition_contract = project.CompetitionManager.deploy(
            account_platform.address,
            signer_address,
            sender=account_platform,
        )

        deployed_address = competition_contract.address

        print()
        print("========================================")
        print("Deploy Success!")
        print("========================================")
        print(f"Contract      : {deployed_address}")

        # Auto set / update COMPETITION_CONTRACT in .env
        update_env(deployed_address)


if __name__ == "__main__":
    cli()
