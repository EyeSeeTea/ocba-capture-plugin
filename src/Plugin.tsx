import { useEffect } from "react";
import { useDataQuery } from "@dhis2/app-runtime";
import { EnrollmentPluginProps, PluginConfigQueryResult } from "./Plugin.types";

export default function Plugin(_props: EnrollmentPluginProps) {
    const settingsDataStore = `dataStore/${process.env.DHIS2_APP_DATASTORE_NAMESPACE}/settings`;
    const pluginConfigQuery = {
        currentUser: {
            resource: "me",
            params: {
                fields: ["id", "username", "userRoles[id,name]"],
            },
        },
        appSettings: {
            resource: settingsDataStore,
        },
    };

    const { loading, error, data } = useDataQuery<PluginConfigQueryResult>(pluginConfigQuery);

    const currentUser = data?.currentUser;
    const appSettings = data?.appSettings;
    const isReady = Boolean(!loading && data && currentUser && appSettings);

    const userRoleIds = currentUser?.userRoles.map((role) => role.id) ?? [];
    const allowedReopenRoles = appSettings?.allowedReopenRoles ?? [];
    const allowedTransferRoles = appSettings?.allowedTransferRoles ?? [];

    const canReopen = userRoleIds.some((roleId) => allowedReopenRoles.includes(roleId));
    const canTransfer = userRoleIds.some((roleId) => allowedTransferRoles.includes(roleId));

    useEffect(() => {
        const parentDocument = getParentDocument();

        const iframe = parentDocument.querySelector<HTMLElement>(`iframe[src="${window.location.href}"]`);
        if (iframe?.parentElement) {
            iframe.parentElement.style.display = "none";
        }
    }, []);

    useEffect(() => {
        const parentDocument = getParentDocument();

        const reopenSelectors = [
            'data-test="widget-enrollment-actions-incomplete"',
            'data-test="widget-enrollment-actions-complete"',
        ];

        const transferSelectors = ['data-test="widget-enrollment-actions-transfer"'];

        hideAction(reopenSelectors, parentDocument, canReopen);
        hideAction(transferSelectors, parentDocument, canTransfer);

        const hideElementsObserver = new MutationObserver(() => {
            hideAction(reopenSelectors, parentDocument, canReopen);
            hideAction(transferSelectors, parentDocument, canTransfer);
        });

        hideElementsObserver.observe(parentDocument.body, {
            childList: true,
            subtree: true,
        });

        return () => {
            hideElementsObserver.disconnect();
        };
    }, [isReady, canReopen, canTransfer]);

    useEffect(() => {
        if (error) {
            console.error(
                `Error loading plugin configuration: ${error.message}. Details: ${JSON.stringify(error.details)}`,
            );
        }
    }, [error]);

    return null;
}

function getParentDocument(): Document {
    if (window.self === window.parent) {
        throw new Error("ocba-capture-plugin must be rendered inside the Capture app");
    }

    return window.parent.document;
}

function hideAction(selectors: string[], parentDocument: Document, canDoAction: boolean) {
    selectors.forEach((selector) => {
        const item = parentDocument.querySelector<HTMLElement>(`[${selector}]`);
        if (!item) return;

        const targetDisplayState = canDoAction ? "" : "none";
        if (item.style.display === targetDisplayState) {
            return;
        }

        item.style.display = targetDisplayState;
    });
}
