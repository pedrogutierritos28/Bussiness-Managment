/*
 * Atajos de teclado y foco de los modales (2026-11-30).
 *
 * - Escape cierra el modal visible mediante su botón Cancelar/Cerrar:
 *   se reutiliza el callback de Dash, sin duplicar lógica de negocio.
 * - Enter confirma SOLO acciones no destructivas (renombrar, compartir o
 *   guardar un usuario). La eliminación de usuarios nunca tiene atajo.
 * - Al abrirse un modal, el foco va a su campo principal (o a Cerrar en
 *   las vistas previas). El observador detecta los cambios de clase o
 *   estilo que hace Dash al abrirlo, también después de navegar.
 */
(function () {
    "use strict";

    if (window.__caLiAtajosModales) {
        return;
    }

    window.__caLiAtajosModales = true;

    const CONFIG = [
        {
            id: "boveda-preview-modal",
            cancel: "boveda-preview-cerrar",
            focus: "boveda-preview-cerrar",
        },
        {
            id: "shared-preview-modal",
            cancel: "shared-preview-cerrar",
            focus: "shared-preview-cerrar",
        },
        {
            id: "boveda-modal",
            cancel: "boveda-edit-cancelar",
            confirm: ["boveda-edit-guardar", "boveda-edit-compartir"],
            focus: "boveda-edit-nombre",
            select: true,
        },
        {
            id: "user-form-container",
            cancel: "cancel-user-button",
            confirm: ["save-user-button"],
            focus: "user-name-input",
        },
        {
            id: "delete-confirm-modal",
            cancel: "cancel-delete-button",
            focus: "delete-password-input",
        },
    ];

    function visible(elemento) {
        if (!elemento || !elemento.isConnected) {
            return false;
        }

        if (elemento.classList.contains("oculto")) {
            return false;
        }

        const estilo = window.getComputedStyle(elemento);

        return estilo.display !== "none" && estilo.visibility !== "hidden";
    }

    function botonUsable(id) {
        const boton = document.getElementById(id);

        return visible(boton) && !boton.disabled ? boton : null;
    }

    function modalActivo() {
        // El último de CONFIG tiene prioridad: eliminación puede abrirse
        // encima del formulario de usuario.
        for (let indice = CONFIG.length - 1; indice >= 0; indice -= 1) {
            const config = CONFIG[indice];
            const modal = document.getElementById(config.id);

            if (visible(modal)) {
                return config;
            }
        }

        return null;
    }

    function confirmar(config) {
        // Tras crear/regenerar una contraseña el formulario sigue abierto
        // para copiarla: Enter no debe repetir la operación.
        if (
            config.id === "user-form-container" &&
            visible(document.getElementById("user-password-box"))
        ) {
            return;
        }

        for (const id of config.confirm || []) {
            const boton = botonUsable(id);

            if (boton) {
                boton.click();
                return;
            }
        }
    }

    function alPulsarTecla(evento) {
        const config = modalActivo();

        if (!config) {
            return;
        }

        if (evento.key === "Escape") {
            const cancelar = botonUsable(config.cancel);

            if (cancelar) {
                evento.preventDefault();
                cancelar.click();
            }

            return;
        }

        if (evento.key !== "Enter" || !config.confirm) {
            return;
        }

        if (
            evento.isComposing ||
            evento.ctrlKey ||
            evento.altKey ||
            evento.metaKey ||
            evento.shiftKey
        ) {
            return;
        }

        const objetivo = evento.target;

        if (!objetivo || objetivo.isContentEditable) {
            return;
        }

        // Enter conserva su significado normal en botones, enlaces,
        // textareas y dropdowns (react-select usa la clase Select).
        if (
            ["BUTTON", "A", "TEXTAREA", "SELECT"].includes(objetivo.tagName) ||
            (typeof objetivo.closest === "function" && objetivo.closest(".Select"))
        ) {
            return;
        }

        evento.preventDefault();
        confirmar(config);
    }

    function iniciar() {
        document.addEventListener("keydown", alPulsarTecla);

        const visibilidad = new WeakMap();

        function revisarFoco() {
            for (const config of CONFIG) {
                const modal = document.getElementById(config.id);

                if (!modal) {
                    continue;
                }

                const estaVisible = visible(modal);
                const estabaVisible = visibilidad.get(modal) || false;

                visibilidad.set(modal, estaVisible);

                if (!estaVisible || estabaVisible) {
                    continue;
                }

                // Espera al final del repintado de Dash; no roba el foco
                // mientras el modal ya está abierto y el usuario escribe.
                window.setTimeout(function () {
                    if (!visible(modal)) {
                        return;
                    }

                    const campo = document.getElementById(config.focus);

                    if (!campo || typeof campo.focus !== "function") {
                        return;
                    }

                    campo.focus({ preventScroll: true });

                    if (config.select && typeof campo.select === "function") {
                        campo.select();
                    }
                }, 0);
            }
        }

        const observador = new MutationObserver(revisarFoco);

        observador.observe(document.body, {
            subtree: true,
            childList: true,
            attributes: true,
            attributeFilter: ["class", "style"],
        });

        revisarFoco();
    }

    if (document.body) {
        iniciar();
    } else {
        document.addEventListener("DOMContentLoaded", iniciar, { once: true });
    }
})();
