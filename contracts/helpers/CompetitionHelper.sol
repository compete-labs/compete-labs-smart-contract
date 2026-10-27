// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {MessageHashUtils} from "@openzeppelin/contracts/utils/cryptography/MessageHashUtils.sol";

/// @title CompetitionHelper
/// @notice Kumpulan helper internal untuk CompetitionManager:
///         - Validasi token listing yang aktif.
///         - Verifikasi tanda tangan (EIP-191) terhadap signer.
library CompetitionHelper {
    // =============================================================
    //                      ERRORS
    // =============================================================

    error TokenNotListed();
    error TokenNotActive();
    error InvalidSignature();
    error SignatureAlreadyUsed();

    // =============================================================
    //                      STRUCTS
    // =============================================================

    struct ListingToken {
        uint256 id;
        address tokenAddress;
        bool isActive;
    }

    // =============================================================
    //                      FUNCTIONS
    // =============================================================

    /// @dev Pastikan token sudah terdaftar dan masih aktif.
    function requireTokenActive(ListingToken storage token) internal view {
        if (token.id == 0) revert TokenNotListed();
        if (!token.isActive) revert TokenNotActive();
    }

    /// @dev Validasi tanda tangan terhadap signerAddress dan tandai telah dipakai (hanya 1 kali per signature).
    function verifySig(
        bytes32 messageHash,
        bytes calldata signature,
        address signerAddress,
        mapping(bytes32 => bool) storage usedSignatures
    ) internal {
        bytes32 sigHash = keccak256(signature);
        if (usedSignatures[sigHash]) revert SignatureAlreadyUsed();
        usedSignatures[sigHash] = true;

        address recovered = ECDSA.recover(
            MessageHashUtils.toEthSignedMessageHash(messageHash),
            signature
        );
        if (recovered != signerAddress) revert InvalidSignature();
    }
}
