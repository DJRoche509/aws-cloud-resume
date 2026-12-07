(() => {
    "use strict";

    const config = window.GRAD_PARTY_CONFIG || {};
    const form = document.getElementById("rsvp-form");
    const fieldset = document.getElementById("invite-fields");
    const inviteStatus = document.getElementById("invite-status");
    const locationStatus = document.getElementById("location-status");
    const locationLabel = document.getElementById("event-location");
    const attendance = document.getElementById("attendance");
    const partySizeField = document.getElementById("party-size-field");
    const partySize = document.getElementById("party-size");
    const submitButton = document.getElementById("submit-rsvp");
    const recoveryForm = document.getElementById("recovery-form");
    const recoveryEmail = document.getElementById("recovery-email");
    const recoveryButton = document.getElementById("submit-recovery");
    const recoveryStatus = document.getElementById("recovery-status");
    const recoverySection = document.getElementById("recovery-section");
    const apiBaseUrl = getApiBaseUrl(config.apiBaseUrl);
    const fragment = new URLSearchParams(window.location.hash.slice(1));
    const inviteToken = fragment.get("invite") || "";
    const accessToken = fragment.get("access") || "";
    const verificationToken = fragment.get("verify-email") || "";
    let rsvpId = fragment.get("rsvpId") || "";
    if (window.location.hash) {
        window.history.replaceState(
            null,
            document.title,
            `${window.location.pathname}${window.location.search}`
        );
    }

    function getApiBaseUrl(value) {
        if (typeof value !== "string" || !value.trim()) {
            return "";
        }
        try {
            const url = new URL(value);
            const isLocalDevelopment =
                url.protocol === "http:" &&
                (url.hostname === "localhost" || url.hostname === "127.0.0.1");
            if (
                (!isLocalDevelopment && url.protocol !== "https:") ||
                url.username ||
                url.password ||
                url.search ||
                url.hash
            ) {
                return "";
            }
            return url.href.replace(/\/+$/, "");
        } catch {
            return "";
        }
    }

    function setStatus(element, message, state = "") {
        element.textContent = message;
        if (state) {
            element.dataset.state = state;
        } else {
            delete element.dataset.state;
        }
    }

    function updatePartySizeVisibility() {
        const attending = attendance.value === "attending";
        partySizeField.hidden = !attending;
        partySize.required = attending;
        partySize.disabled = !attending;
        if (!attending) {
            partySize.value = "0";
        } else if (partySize.value === "0") {
            partySize.value = "1";
        }
    }

    async function loadVenue() {
        if (!apiBaseUrl) {
            setStatus(locationStatus, "Full location details will be shared closer to the celebration.");
            return;
        }
        try {
            const response = await fetch(`${apiBaseUrl}/venue`, {
                method: "GET",
                headers: { Accept: "application/json" },
                cache: "no-store"
            });
            if (!response.ok) {
                throw new Error("Venue request failed.");
            }
            const result = await response.json();
            if (typeof result.location !== "string" || !result.location.trim()) {
                throw new Error("Venue response was incomplete.");
            }
            locationLabel.textContent = result.location;
            setStatus(locationStatus, "");
        } catch {
            setStatus(
                locationStatus,
                "We couldn't load the latest location details. Please check back soon.",
                "error"
            );
        }
    }

    async function loadRsvp() {
        if (!apiBaseUrl || !rsvpId || (!inviteToken && !accessToken)) {
            return false;
        }
        try {
            const response = await fetch(
                `${apiBaseUrl}/rsvps/${encodeURIComponent(rsvpId)}`,
                {
                    method: "GET",
                    headers: {
                        Accept: "application/json",
                        Authorization: `Bearer ${inviteToken || accessToken}`
                    },
                    cache: "no-store"
                }
            );
            const result = await response.json();
            if (!response.ok) {
                throw new Error(
                    typeof result.error === "string"
                        ? result.error
                        : "We couldn't load your RSVP. Please try again."
                );
            }

            rsvpId = result.rsvpId;
            document.getElementById("guest-name").value = result.name || "";
            document.getElementById("guest-email").value =
                result.pendingEmail || result.email || "";
            attendance.value = result.attendance || "";
            partySize.max = String(Math.min(6, Number(result.maxPartySize) || 1));
            partySize.value = String(result.partySize || 1);
            document.getElementById("dietary-notes").value = result.dietaryNotes || "";
            fieldset.disabled = false;
            updatePartySizeVisibility();
            let loadedMessage = result.saved
                ? "Your saved RSVP is ready to review or update."
                : "Your invitation is ready. Please send your reply below.";
            if (result.pendingEmail && result.emailVerificationPending) {
                loadedMessage =
                    "Your RSVP is saved. Verify the new email using the link we sent; your current verified email remains active until then.";
            } else if (result.pendingEmail) {
                loadedMessage =
                    "Your previous email verification link expired. Submit your RSVP to request a fresh link.";
            }
            setStatus(
                inviteStatus,
                loadedMessage
            );
            submitButton.textContent = result.saved ? "Update my RSVP" : "Send my RSVP";
            return true;
        } catch (error) {
            recoverySection.hidden = false;
            setStatus(
                inviteStatus,
                error instanceof Error ? error.message : "We couldn't load your RSVP.",
                "error"
            );
            return false;
        }
    }

    async function verifyEmail() {
        if (!apiBaseUrl) {
            setStatus(inviteStatus, "Email verification is not available yet. Please try again later.", "error");
            return;
        }
        try {
            const response = await fetch(`${apiBaseUrl}/rsvps/verify-email`, {
                method: "POST",
                headers: {
                    Accept: "application/json",
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({ verificationToken }),
                cache: "no-store"
            });
            const result = await response.json();
            if (!response.ok) {
                throw new Error(
                    typeof result.error === "string"
                        ? result.error
                        : "We couldn't verify this email. Please try again."
                );
            }
            setStatus(
                inviteStatus,
                "Your email is verified and will receive future RSVP confirmations. Return to your invitation link to review or update your RSVP.",
                "success"
            );
        } catch (error) {
            recoverySection.hidden = false;
            setStatus(
                inviteStatus,
                error instanceof Error ? error.message : "We couldn't verify this email.",
                "error"
            );
        }
    }

    async function requestRecovery(event) {
        event.preventDefault();
        if (!apiBaseUrl || !recoveryForm.reportValidity()) {
            if (!apiBaseUrl) {
                setStatus(recoveryStatus, "Recovery is not available yet. Please try again later.", "error");
            }
            return;
        }
        recoveryButton.disabled = true;
        setStatus(recoveryStatus, "Checking for your invitation…");
        try {
            const response = await fetch(`${apiBaseUrl}/rsvp-recovery`, {
                method: "POST",
                headers: {
                    Accept: "application/json",
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({ email: recoveryEmail.value.trim() }),
                cache: "no-store"
            });
            const result = await response.json();
            if (!response.ok) {
                throw new Error(
                    typeof result.error === "string"
                        ? result.error
                        : "Recovery is temporarily unavailable. Please try again later."
                );
            }
            setStatus(recoveryStatus, result.message, "success");
        } catch (error) {
            setStatus(
                recoveryStatus,
                error instanceof Error ? error.message : "Recovery is temporarily unavailable.",
                "error"
            );
        } finally {
            recoveryButton.disabled = false;
        }
    }

    function allowedGiftLink(platform, value) {
        if (typeof value !== "string" || !value) {
            return "";
        }
        try {
            const url = new URL(value);
            if (url.protocol !== "https:" || url.username || url.password) {
                return "";
            }
            const host = url.hostname.toLowerCase();
            const hosts = {
                Venmo: ["venmo.com", "www.venmo.com"],
                "Cash App": ["cash.app", "www.cash.app"],
                Zelle: ["zellepay.com", "www.zellepay.com"]
            };
            if (!hosts[platform]?.includes(host)) {
                return "";
            }
            return url.href;
        } catch {
            return "";
        }
    }

    function allowedQrImage(value) {
        if (
            typeof value !== "string" ||
            !/^\.\/gift-qr\/[A-Za-z0-9._-]+\.(?:png|webp)$/i.test(value)
        ) {
            return "";
        }
        return value;
    }

    function renderGiftOptions() {
        const options = Array.isArray(config.giftOptions) ? config.giftOptions : [];
        const container = document.getElementById("gift-options");
        const placeholder = document.getElementById("gift-placeholder");
        const supportedPlatforms = new Set(["Venmo", "Cash App", "Zelle"]);
        let count = 0;

        for (const option of options) {
            if (
                !option ||
                !supportedPlatforms.has(option.platform) ||
                typeof option.recipient !== "string" ||
                !option.recipient.trim()
            ) {
                continue;
            }
            const link = allowedGiftLink(option.platform, option.url);
            const qrImage = allowedQrImage(option.qrImage);
            if (!link && !qrImage) {
                continue;
            }

            const card = document.createElement("article");
            card.className = "gift-card";
            const heading = document.createElement("h3");
            heading.textContent = option.platform;
            const recipient = document.createElement("p");
            recipient.className = "gift-recipient";
            recipient.textContent = option.recipient.trim();
            card.append(heading, recipient);

            if (qrImage) {
                const image = document.createElement("img");
                image.className = "gift-qr";
                image.src = qrImage;
                image.alt = `Official ${option.platform} payment QR code for ${option.recipient.trim()}`;
                image.loading = "lazy";
                card.append(image);
            }
            if (link) {
                const anchor = document.createElement("a");
                anchor.className = "gift-link";
                anchor.href = link;
                anchor.target = "_blank";
                anchor.rel = "noopener noreferrer";
                anchor.textContent = `Open ${option.platform}`;
                card.append(anchor);
            }
            container.append(card);
            count += 1;
        }

        placeholder.hidden = count > 0;
    }

    async function submitRsvp(event) {
        event.preventDefault();
        if (!apiBaseUrl) {
            setStatus(
                inviteStatus,
                "The RSVP form is not available yet. Please check back soon or contact me directly.",
                "error"
            );
            return;
        }
        if (!inviteToken && !(accessToken && rsvpId)) {
            setStatus(
                inviteStatus,
                "Open your personal invitation or recovery link to access the RSVP form.",
                "error"
            );
            return;
        }
        if (!form.reportValidity()) {
            return;
        }

        const payload = {
            name: document.getElementById("guest-name").value.trim(),
            email: document.getElementById("guest-email").value.trim(),
            attendance: attendance.value,
            partySize: attendance.value === "attending" ? Number(partySize.value) : 0,
            dietaryNotes: document.getElementById("dietary-notes").value.trim()
        };
        const usingRecovery = !inviteToken && Boolean(accessToken);
        const url = usingRecovery
            ? `${apiBaseUrl}/rsvps/${encodeURIComponent(rsvpId)}`
            : `${apiBaseUrl}/rsvps`;
        const headers = {
            Accept: "application/json",
            "Content-Type": "application/json"
        };
        if (usingRecovery) {
            headers.Authorization = `Bearer ${accessToken}`;
        } else {
            payload.inviteToken = inviteToken;
        }
        submitButton.disabled = true;
        setStatus(inviteStatus, "Saving your reply…");

        try {
            const response = await fetch(url, {
                method: usingRecovery ? "PUT" : "POST",
                headers,
                body: JSON.stringify(payload),
                cache: "no-store"
            });
            const result = await response.json();
            if (!response.ok) {
                throw new Error(
                    typeof result.error === "string"
                        ? result.error
                        : "We couldn't save your RSVP. Please try again."
                );
            }

            rsvpId = result.rsvpId || rsvpId;
            const confirmationNote = {
                sent: " We also sent an RSVP confirmation to your current verified email.",
                recently_sent: " Your RSVP confirmation was sent recently; please check your inbox.",
                pending: " The confirmation email is being processed; please check your inbox shortly."
            }[result.confirmationEmail] ||
                " We couldn't confirm delivery of the RSVP confirmation to your current verified email.";
            if (result.emailUpdate === "sent") {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved. We sent a verification link to the new email; future confirmations will go there after you verify it." +
                        confirmationNote,
                    "success"
                );
            } else if (result.emailUpdate === "pending") {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved. Please use the verification link sent to your new email. Your current verified email remains active until then." +
                        confirmationNote,
                    "success"
                );
            } else if (result.emailUpdate === "rate_limited") {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved, but please wait before requesting another email change. Your current verified email remains active." +
                        confirmationNote,
                    "success"
                );
            } else if (result.emailUpdate === "failed") {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved, but we couldn't send the email verification link. Your current verified email remains active; please try again later." +
                        confirmationNote,
                    "success"
                );
            } else if (result.confirmationEmail === "sent") {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved. A confirmation was sent to your verified email address.",
                    "success"
                );
            } else if (result.confirmationEmail === "recently_sent") {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved. A confirmation email was sent recently; please check your inbox.",
                    "success"
                );
            } else if (result.confirmationEmail === "pending") {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved. The confirmation email is being processed; please check your inbox shortly.",
                    "success"
                );
            } else {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved, but we couldn't confirm the email. Please contact me if you need a confirmation.",
                    "success"
                );
            }
            submitButton.textContent = "Update my RSVP";
        } catch (error) {
            setStatus(
                inviteStatus,
                error instanceof Error ? error.message : "We couldn't save your RSVP. Please try again.",
                "error"
            );
        } finally {
            submitButton.disabled = false;
        }
    }

    attendance.addEventListener("change", updatePartySizeVisibility);
    form.addEventListener("submit", submitRsvp);
    recoveryForm.addEventListener("submit", requestRecovery);
    renderGiftOptions();
    updatePartySizeVisibility();

    recoverySection.hidden = Boolean(inviteToken || accessToken || verificationToken);
    if (verificationToken) {
        setStatus(inviteStatus, "Verifying your email…");
        verifyEmail();
    } else if (inviteToken || accessToken) {
        if (rsvpId) {
            loadRsvp();
        } else if (inviteToken) {
            fieldset.disabled = false;
            setStatus(inviteStatus, "Your invitation link is ready. Please send your reply below.");
        } else {
            recoverySection.hidden = false;
            setStatus(inviteStatus, "This recovery link is incomplete. Please request a new one.", "error");
        }
    } else {
        setStatus(inviteStatus, "Open your personal invitation link or recover it by email.");
    }

    loadVenue();
})();
