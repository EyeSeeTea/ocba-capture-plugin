export type EnrollmentPluginProps = {
    programId: string;
    orgUnitId: string;
    enrollmentId: string;
    teiId: string;
    programStageId?: string;
    eventId?: string;
    navigate: (url: string) => void;
};

export interface UserRole {
    id: string;
    name: string;
}

export interface CurrentUserResponse {
    id: string;
    username: string;
    userRoles: UserRole[];
}

export interface AppSettingsResponse {
    allowedReopenRoles: string[];
    allowedTransferRoles: string[];
}

export interface PluginConfigQueryResult {
    currentUser: CurrentUserResponse;
    appSettings: AppSettingsResponse;
}
