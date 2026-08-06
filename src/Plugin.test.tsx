import { jest, describe, it, expect, beforeEach, afterEach } from "@jest/globals";
import { render, cleanup } from "@testing-library/react";
import React from "react";

import Plugin from "./Plugin";
import { EnrollmentPluginProps } from "./Plugin.types";

let mockUseDataQueryReturn: any = {
    loading: false,
    error: undefined,
    data: {
        currentUser: { id: "u1", username: "user", userRoles: [] },
        appSettings: { allowedReopenRoles: [], allowedTransferRoles: [] },
    },
};

jest.mock("@dhis2/app-runtime", () => ({
    useDataQuery: () => mockUseDataQueryReturn,
}));

const mockProps: EnrollmentPluginProps = {
    programId: "programId",
    orgUnitId: "orgUnitId",
    enrollmentId: "enrollmentId",
    teiId: "teiId",
    navigate: jest.fn(),
};

let observerInstances: MockMutationObserver[] = [];

class MockMutationObserver implements MutationObserver {
    public callback: MutationCallback;

    constructor(callback: MutationCallback) {
        this.callback = callback;
        observerInstances.push(this);
    }

    observe = jest.fn();
    disconnect = jest.fn();
    takeRecords = jest.fn(() => []);

    trigger() {
        this.callback([], this);
    }
}

describe("Plugin", () => {
    beforeEach(() => {
        observerInstances = [];
        global.MutationObserver = MockMutationObserver as unknown as typeof MutationObserver;
        document.body.innerHTML = "";
        Object.defineProperty(window, "parent", {
            configurable: true,
            value: {
                document: window.document,
            },
        });

        // default mock: data is ready and user has no special roles
        mockUseDataQueryReturn = {
            loading: false,
            error: undefined,
            data: {
                currentUser: { id: "u1", username: "user", userRoles: [] },
                appSettings: { allowedReopenRoles: [], allowedTransferRoles: [] },
            },
        };
    });

    afterEach(() => {
        jest.restoreAllMocks();
        cleanup();
        document.body.innerHTML = "";
    });

    const renderPlugin = () => render(<Plugin {...mockProps} />);

    const triggerObserver = () => {
        const observer = observerInstances[observerInstances.length - 1];

        if (!observer) {
            throw new Error("Expected MutationObserver instance to exist");
        }

        observer.trigger();
    };

    const createElement = (testId: string): HTMLDivElement => {
        const element = document.createElement("div");
        element.setAttribute("data-test", testId);
        document.body.appendChild(element);
        return element;
    };

    it("hides incomplete", () => {
        const element = createElement("widget-enrollment-actions-incomplete");

        const { unmount } = renderPlugin();

        triggerObserver();

        expect(element.style.display).toBe("none");

        unmount();
    });

    it("hides complete", () => {
        const element = createElement("widget-enrollment-actions-complete");

        const { unmount } = renderPlugin();

        triggerObserver();

        expect(element.style.display).toBe("none");

        unmount();
    });

    it("hides transfer", () => {
        const element = createElement("widget-enrollment-actions-transfer");

        const { unmount } = renderPlugin();

        triggerObserver();

        expect(element.style.display).toBe("none");

        unmount();
    });

    it("does not hide reopen action if user can reopen", () => {
        mockUseDataQueryReturn = {
            loading: false,
            error: undefined,
            data: {
                currentUser: { id: "u1", username: "user", userRoles: [{ id: "reopen-role", name: "Reopen" }] },
                appSettings: { allowedReopenRoles: ["reopen-role"], allowedTransferRoles: [] },
            },
        };

        const element = createElement("widget-enrollment-actions-incomplete");
        const element2 = createElement("widget-enrollment-actions-complete");

        const { unmount } = renderPlugin();

        triggerObserver();

        expect(element.style.display).not.toBe("none");
        expect(element2.style.display).not.toBe("none");

        unmount();
    });

    it("does not hide transfer action if user can transfer", () => {
        mockUseDataQueryReturn = {
            loading: false,
            error: undefined,
            data: {
                currentUser: { id: "u1", username: "user", userRoles: [{ id: "transfer-role", name: "Transfer" }] },
                appSettings: { allowedReopenRoles: [], allowedTransferRoles: ["transfer-role"] },
            },
        };

        const element = createElement("widget-enrollment-actions-transfer");

        const { unmount } = renderPlugin();

        triggerObserver();

        expect(element.style.display).not.toBe("none");

        unmount();
    });

    it("throws if not in Capture app", () => {
        const originalParent = window.parent;
        const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation(() => {});

        Object.defineProperty(window, "parent", {
            configurable: true,
            value: window,
        });

        try {
            expect(() => renderPlugin()).toThrow("ocba-capture-plugin must be rendered inside the Capture app");
        } finally {
            Object.defineProperty(window, "parent", {
                configurable: true,
                value: originalParent,
            });
            consoleErrorSpy.mockRestore();
        }
    });

    it("hides all actions when the data query fails", () => {
        const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation(() => {});
        mockUseDataQueryReturn = {
            loading: false,
            error: {
                message: "Failed to load datastore settings",
                details: { code: "DATASOURCE_NOT_CONFIGURED" },
            },
            data: undefined,
        };

        const incomplete = createElement("widget-enrollment-actions-incomplete");
        const complete = createElement("widget-enrollment-actions-complete");
        const transfer = createElement("widget-enrollment-actions-transfer");

        const { unmount } = renderPlugin();

        triggerObserver();

        expect(incomplete.style.display).toBe("none");
        expect(complete.style.display).toBe("none");
        expect(transfer.style.display).toBe("none");

        consoleErrorSpy.mockRestore();
        unmount();
    });

    it("applies datastore settings when the data becomes ready", () => {
        mockUseDataQueryReturn = {
            loading: true,
            error: undefined,
            data: undefined,
        };

        const incomplete = createElement("widget-enrollment-actions-incomplete");
        const complete = createElement("widget-enrollment-actions-complete");
        const transfer = createElement("widget-enrollment-actions-transfer");

        const { rerender, unmount } = render(<Plugin {...mockProps} />);

        triggerObserver();

        expect(incomplete.style.display).toBe("none");
        expect(complete.style.display).toBe("none");
        expect(transfer.style.display).toBe("none");

        mockUseDataQueryReturn = {
            loading: false,
            error: undefined,
            data: {
                currentUser: {
                    id: "u1",
                    username: "user",
                    userRoles: [{ id: "transfer-role", name: "Transfer" }],
                },
                appSettings: {
                    allowedReopenRoles: [],
                    allowedTransferRoles: ["transfer-role"],
                },
            },
        };

        rerender(<Plugin {...mockProps} />);
        triggerObserver();

        expect(incomplete.style.display).toBe("none");
        expect(complete.style.display).toBe("none");
        expect(transfer.style.display).toBe("");
        unmount();
    });
});
