#if WITH_DEV_AUTOMATION_TESTS
#include "Dom/JsonObject.h"
#include "Engine/Engine.h"
#include "Engine/World.h"
#include "Misc/AutomationTest.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"

// Probe the loaded collision scene, independently of both the GLB and Python's edge flags.
// Only use the road cross-sections for positioning. The runtime display file need not list barriers.
IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenRoadEdgeProbe, "Tianmen.Physics.RoadEdges",
    EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenRoadEdgeProbe::RunTest(const FString& Parameters)
{
    UWorld* Map = nullptr;
    for (const FWorldContext& Context : GEngine->GetWorldContexts())
    {
        if (Context.WorldType == EWorldType::Game && Context.World()
            && Context.World()->GetMapName().EndsWith(TEXT("Lvl_TianmenGraybox")))
        {
            Map = Context.World();
            break;
        }
    }
    if (!Map)
    {
        AddError(TEXT("Run RoadEdges in the Lvl_TianmenGraybox game world"));
        return false;
    }
    FString Source;
    TSharedPtr<FJsonObject> File;
    if (!FFileHelper::LoadFileToString(Source, *FPaths::Combine(FPaths::ProjectContentDir(), TEXT("Tianmen/Data/TianmenRoadDisplay.json")))
        || !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Source), File) || !File.IsValid())
    {
        AddError(TEXT("Cannot read road reference"));
        return false;
    }
    auto Position = [](const TArray<TSharedPtr<FJsonValue>>& Values)
    {
        return FVector(Values[0]->AsNumber(), Values[1]->AsNumber(), Values[2]->AsNumber());
    };
    const FVector Origin = Position(File->GetArrayField(TEXT("origin_rover_m")));
    const auto& Samples = File->GetArrayField(TEXT("road_samples"));
    if (!TestTrue(TEXT("Road sections available"), Samples.Num() > 1)) { return false; }

    const FCollisionQueryParams Params(SCENE_QUERY_STAT(TianmenRoadEdge), true);
    auto Trace = [Map, &Params](const FVector& From, const FVector& To) -> AActor*
    {
        FHitResult Hit;
        Map->LineTraceSingleByObjectType(Hit, From, To, FCollisionObjectQueryParams(ECC_WorldStatic), Params);
        return Hit.GetActor();
    };
    for (const bool bRight : {false, true})
    {
        const TCHAR* Side = bRight ? TEXT("right_m") : TEXT("left_m");
        double BarrierM = 0.0, OtherM = 0.0, OpenM = 0.0;
        int32 RoadHits = 0;
        for (int32 I = 1; I < Samples.Num(); ++I)
        {
            const auto& A = Samples[I-1]->AsObject();
            const auto& B = Samples[I]->AsObject();
            const double Start = A->GetNumberField(TEXT("s_m")), End = B->GetNumberField(TEXT("s_m"));
            auto Mid = [&](const TCHAR* Key)
            {
                const FVector Point = 0.5 * (Position(A->GetArrayField(Key)) + Position(B->GetArrayField(Key)));
                return (Point - Origin) * FVector(100, -100, 100);
            };
            const FVector Edge = Mid(Side);
            const FVector Out = (Edge - Mid(TEXT("center_m"))).GetSafeNormal2D();
            const FVector Inside = Edge - Out * 25.0;
            const AActor* Support = Trace(Inside + FVector(0,0,30), Inside - FVector(0,0,30));
            RoadHits += Support && Support->ActorHasTag(TEXT("Road"));
            const FVector Lifted = Edge + FVector(0,0,40);
            const AActor* Obstacle = Trace(Lifted - Out * 40.0, Lifted + Out * 40.0);
            if (!Obstacle) { OpenM += End - Start; }
            else if (Obstacle->ActorHasTag(TEXT("Guardrails"))) { BarrierM += End - Start; }
            else { OtherM += End - Start; }
            for (const double M : {5187.035, 5236.269, 5386.811, 5412.619, 5509.265})
            {
                if (Start <= M && M < End)
                {
                    UE_LOG(LogTemp, Display, TEXT("TIANMEN_EDGE side=%s sample=%.3f interval=[%.3f,%.3f] obstacle=%s support=%s"),
                        Side, M, Start, End, *GetNameSafe(Obstacle), *GetNameSafe(Support));
                }
            }
        }
        UE_LOG(LogTemp, Display, TEXT("TIANMEN_EDGE side=%s road_hits=%d/%d barrier_m=%.3f other_m=%.3f open_m=%.3f"),
            Side, RoadHits, Samples.Num()-1, BarrierM, OtherM, OpenM);
        TestTrue(TEXT("Traces aligned to the loaded road"), RoadHits >= 0.99 * (Samples.Num()-1));
        if (bRight) { TestTrue(TEXT("Both a protected edge and an opening"), BarrierM > 0.0 && OpenM > 0.0); }
    }
    return !HasAnyErrors();
}
#endif
