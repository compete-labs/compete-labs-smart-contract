// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";

import {ManagerStorage} from "./ManagerStorage.sol";
import {CompetitionHelper} from "../helpers/CompetitionHelper.sol";

/// @title TeamPaymentModule
/// @notice Escrow biaya tim untuk pembayaran dan penarikan dana kompetisi.
abstract contract TeamPaymentModule is ManagerStorage {
    using SafeERC20 for IERC20;

    error NativeFromMismatch();

    event TeamPaymentCreated(
        uint256 indexed competitionId,
        string cid,
        address indexed token,
        address indexed from,
        address to,
        uint256 amount,
        bytes signature
    );

    event TeamPaymentWithdrawn(
        uint256 indexed competitionId,
        address indexed token,
        address indexed to,
        uint256 amount
    );

    /// @notice Membayar biaya tim untuk sebuah kompetisi.
    /// @dev Mendukung native token dan ERC-20.
    /// Dana disimpan dalam kontrak sebagai escrow.
    function paymentCreateTeam(
        uint256 _competitionId,
        string calldata cid,
        bytes calldata _signature
    ) external payable {
        Competitions storage comp = competitions[_competitionId];

        if (comp.id == 0) revert CompetitionDoesNotExist();

        // Verifikasi signature dan mencegah replay.
        CompetitionHelper.verifySig(
            keccak256(abi.encodePacked(address(this), _competitionId, cid)),
            _signature,
            signerAddress,
            usedSignatures
        );

        address token = comp.payment.tokenAddress;
        uint256 fee = comp.payment.fee;

        if (token == address(0)) {
            // Pembayaran menggunakan native token.
            if (msg.value != fee) revert IncorrectNativeAmount();
        } else {
            // Pembayaran menggunakan ERC-20.
            if (msg.value != 0) revert IncorrectNativeAmount();

            IERC20(token).safeTransferFrom(msg.sender, address(this), fee);
        }

        totalPaid[_competitionId][token] += fee;

        emit TeamPaymentCreated(
            _competitionId,
            cid,
            token,
            msg.sender,
            address(this),
            fee,
            _signature
        );
    }

    /// @notice Menarik dana hasil pembayaran tim dari escrow.
    /// @dev Hanya organisasi kompetisi yang dapat melakukan claim.
    /// Penarikan diizinkan setelah hadiah selesai didistribusikan.
    function claimTeamPayment(
        uint256 _competitionId
    ) external onlyOrganization(_competitionId) {
        if (!prizesDistributed[_competitionId]) {
            revert PrizesNotDistributed();
        }

        Competitions storage comp = competitions[_competitionId];
        address token = comp.payment.tokenAddress;

        uint256 total = totalPaid[_competitionId][token];

        if (totalPaid[_competitionId][token] < total) {
            revert InsufficientPrizeBalance();
        }

        // Kurangi saldo sebelum transfer untuk keamanan.
        totalPaid[_competitionId][token] -= total;

        if (token == address(0)) {
            // Mengirim native token kepada organisasi.
            (bool ok, ) = payable(msg.sender).call{value: total}("");

            if (!ok) revert TransferFailed();
        } else {
            // Mengirim ERC-20 kepada organisasi.
            IERC20(token).safeTransfer(msg.sender, total);
        }

        emit TeamPaymentWithdrawn(_competitionId, token, msg.sender, total);
    }
}
