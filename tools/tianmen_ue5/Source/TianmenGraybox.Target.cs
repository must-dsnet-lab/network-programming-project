using UnrealBuildTool;

public class TianmenGrayboxTarget : TargetRules
{
    public TianmenGrayboxTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Game;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
        ExtraModuleNames.Add("TianmenGraybox");
    }
}
