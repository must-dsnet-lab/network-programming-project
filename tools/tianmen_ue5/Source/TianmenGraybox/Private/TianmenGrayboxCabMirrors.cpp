#include "TianmenGrayboxTruck.h"

#include "Camera/CameraComponent.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Engine/GameViewportClient.h"
#include "Engine/LocalPlayer.h"
#include "GameFramework/PlayerController.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Math/RotationMatrix.h"
#include "Misc/App.h"
#include "ProceduralMeshComponent.h"
#include "SceneView.h"
#include "TianmenMirrorVisibility.h"
#if __has_include("TianmenTwinMirrorLensData.inl")
#include "TianmenTwinMirrorLensData.inl"
#define TIANMEN_LOCAL_LENSES 1
#else
#define TIANMEN_LOCAL_LENSES 0
#endif
#include "TianmenTwinMirrorPlacement.inl"

namespace
{
constexpr int32 MainMirrorCount = 2;
constexpr int32 TwinMirrorCount = 4;
constexpr double MirrorUpdateSeconds = 1.0 / 48.0;
constexpr double TwinMirrorChromaReduction = 0.45;
const TCHAR* const MirrorNames[TwinMirrorCount] = {
    TEXT("LeftMain"), TEXT("RightMain"), TEXT("LeftWide"), TEXT("RightWide")
};

#if TIANMEN_LOCAL_LENSES
FVector TwinMirrorTranslation(int32 Index, bool bAdjusted)
{
    if (!bAdjusted)
    {
        return FVector::ZeroVector;
    }
    return Index % 2 == 0 ? TianmenTwinMirrorPlacement::LeftOffsetCm
        : TianmenTwinMirrorPlacement::RightOffsetCm;
}

struct FReflectionRay
{
    double Horizontal;
    double Vertical;
};

FVector LensVertex(const TianmenTwinLens::Mesh& Lens, const FVector& Vertex)
{
    // Separate the duplicate optical face from the factory material by a fraction of a millimeter.
    return Vertex + Lens.SurfaceNormal * 0.035;
}

void RefineLens(TArray<FVector>& Vertices, TArray<int32>& Triangles)
{
    TMap<uint64, int32> Midpoints;
    const auto Midpoint = [&](int32 First, int32 Second)
    {
        const uint64 Key = (uint64(FMath::Min(First, Second)) << 32) | uint32(FMath::Max(First, Second));
        if (const int32* Existing = Midpoints.Find(Key))
        {
            return *Existing;
        }
        const FVector Point = (Vertices[First] + Vertices[Second]) * 0.5;
        const int32 Index = Vertices.Add(Point);
        Midpoints.Add(Key, Index);
        return Index;
    };
    TArray<int32> Refined;
    Refined.Reserve(Triangles.Num() * 4);
    for (int32 Start = 0; Start < Triangles.Num(); Start += 3)
    {
        const int32 A = Triangles[Start], B = Triangles[Start + 1], C = Triangles[Start + 2];
        const int32 AB = Midpoint(A, B), BC = Midpoint(B, C), CA = Midpoint(C, A);
        Refined.Append({A, AB, CA, AB, B, BC, CA, BC, C, AB, BC, CA});
    }
    Triangles = MoveTemp(Refined);
}
#endif
}

void ATianmenGrayboxTruck::CreateCabMirrors(UStaticMesh* Plane, UStaticMesh* Cube)
{
    const auto MakePart = [this](const FName Name, UStaticMesh* Mesh)
    {
        auto* Part = CreateDefaultSubobject<UStaticMeshComponent>(Name);
        Part->SetupAttachment(CabRoot);
        Part->SetStaticMesh(Mesh);
        Part->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        Part->SetGenerateOverlapEvents(false);
        Part->SetCastShadow(false);
        Part->SetOnlyOwnerSee(true);
        return Part;
    };
    for (int32 Index = 0; Index < TwinMirrorCount; ++Index)
    {
        auto* Lens = CreateDefaultSubobject<UProceduralMeshComponent>(
            *FString::Printf(TEXT("Twin%sLens"), MirrorNames[Index]));
        Lens->SetupAttachment(GetRootComponent());
        Lens->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        Lens->SetGenerateOverlapEvents(false);
        Lens->SetCastShadow(false);
        Lens->SetAffectDynamicIndirectLighting(false);
        Lens->SetAffectDistanceFieldLighting(false);
        Lens->SetOnlyOwnerSee(true);
        Lens->SetVisibility(false);
        TwinMirrorLenses.Add(Lens);

        auto* Capture = CreateDefaultSubobject<USceneCaptureComponent2D>(
            *FString::Printf(TEXT("Cab%sMirrorCapture"), MirrorNames[Index]));
        Capture->SetupAttachment(GetRootComponent());
        Capture->MaxViewDistanceOverride = Index < MainMirrorCount ? 11500.0f : 5500.0f;
        Capture->LODDistanceFactor = 1.25f;
        // Sample the light behind the truck before exposure and tonemapping. The
        // driver's view applies both once, along with the rest of the world.
        Capture->CaptureSource = ESceneCaptureSource::SCS_SceneColorHDRNoAlpha;
        Capture->bCaptureEveryFrame = false;
        Capture->bCaptureOnMovement = false;
        Capture->bUseRayTracingIfEnabled = false;
        TArray<FEngineShowFlagsSetting> CheapFlags;
        for (const TCHAR* Flag : {TEXT("MotionBlur"), TEXT("TemporalAA"), TEXT("Bloom"), TEXT("EyeAdaptation"),
            TEXT("AmbientOcclusion"), TEXT("VolumetricFog"), TEXT("ScreenSpaceReflections"),
            TEXT("LumenGlobalIllumination"), TEXT("LumenReflections")})
        {
            CheapFlags.Emplace_GetRef().ShowFlagName = Flag;
        }
        Capture->SetShowFlagSettings(CheapFlags);
        CabMirrorCaptures.Add(Capture);

        if (Index < MainMirrorCount)
        {
            const double Side = Index == 0 ? -1.0 : 1.0;
            const FVector Position(442.0, Side * 151.0, 130.0);
            const FVector GrayboxEye(302.0, -66.0, 122.0);
            const FRotator Rotation = FRotationMatrix::MakeFromZX((GrayboxEye - Position).GetSafeNormal(),
                FVector::RightVector).Rotator();
            auto* Bracket = MakePart(*FString::Printf(TEXT("Cab%sMirrorBracket"), MirrorNames[Index]), Cube);
            Bracket->SetRelativeLocation(FVector(447.0, Side * 138.0, 106.0));
            Bracket->SetRelativeScale3D(FVector(0.12, 0.37, 0.08));
            auto* Housing = MakePart(*FString::Printf(TEXT("Cab%sMirrorHousing"), MirrorNames[Index]), Cube);
            Housing->SetRelativeLocationAndRotation(Position, Rotation);
            Housing->SetRelativeScale3D(FVector(0.390, 0.587, 0.044));
            auto* Screen = MakePart(*FString::Printf(TEXT("Cab%sMirrorImage"), MirrorNames[Index]), Plane);
            Screen->SetAffectDynamicIndirectLighting(false);
            Screen->SetAffectDistanceFieldLighting(false);
            Screen->SetRelativeLocationAndRotation(Position + Rotation.RotateVector(FVector(0.0, 0.0, 2.4)), Rotation);
            Screen->SetRelativeScale3D(FVector(0.355, 0.542, 1.0));
            CabMirrorScreens.Add(Screen);
            Capture->SetRelativeLocationAndRotation(FVector(441.0, Side * 160.0, 132.0),
                FRotator(-12.0, 180.0 + Side * 5.0, 0.0));
            Capture->FOVAngle = 44.0f;
        }
    }
}

void ATianmenGrayboxTruck::FitCabMirrorsToTwinmotion()
{
#if TIANMEN_LOCAL_LENSES
    for (int32 Index = 0; Index < TwinMirrorCount; ++Index)
    {
        const TianmenTwinLens::Mesh& Lens = TianmenTwinLens::Meshes[Index];
        TArray<FVector> Vertices;
        Vertices.Reserve(Lens.Vertices.Num());
        for (const FVector& Vertex : Lens.Vertices)
        {
            Vertices.Add(LensVertex(Lens, Vertex));
        }
        TArray<int32> Triangles;
        Triangles.Append(Lens.Indices.GetData(), Lens.Indices.Num());
        // Keep the donor boundary and sample the convex projection inside it.
        RefineLens(Vertices, Triangles);
        RefineLens(Vertices, Triangles);
        TwinMirrorLenses[Index]->SetRelativeLocation(TwinMirrorTranslation(Index, bRuntimeMirrorsAdjusted));
        TwinMirrorLenses[Index]->CreateMeshSection_LinearColor(0, Vertices, Triangles, {}, {}, {}, {}, false);
        UpdateTwinMirrorOptics(Index);
    }
#endif
}

void ATianmenGrayboxTruck::UpdateTwinMirrorOptics(int32 Index)
{
#if TIANMEN_LOCAL_LENSES
    const TianmenTwinLens::Mesh& Lens = TianmenTwinLens::Meshes[Index];
    const FVector Translation = TwinMirrorLenses[Index]->GetRelativeLocation();
    const FVector Center = Lens.Center + Translation;
    const double Side = Index % 2 == 0 ? -1.0 : 1.0;
    const bool bWide = Index >= MainMirrorCount;
    const FVector NeutralEye = TwinCabEyePosition();
    const FVector Eye = bCabView ? GetActorTransform().InverseTransformPosition(Camera->GetComponentLocation()) : NeutralEye;
    // Only the eye relative to the cab changes the optical projection. Driving
    // moves both together. Keep capturing the world even when UVs are unchanged.
    if (MirrorEyeCm[Index].Equals(Eye, 0.001)) { return; }
    const FVector GroundTarget = bWide ? FVector(-1500.0, Side * 655.0, -190.0)
        : FVector(-3700.0, Side * 335.0, -190.0);
    const FVector Aim = (GroundTarget - Center).GetSafeNormal();
    // Calibrate the neutral specular axis as the bisector of the eye and roadway rays.
    const FVector OpticalAxis = ((NeutralEye - Center).GetSafeNormal() + Aim).GetSafeNormal();
    const FVector Forward = (Center - Eye).GetSafeNormal().MirrorByVector(OpticalAxis);
    const FRotator Rotation = FRotationMatrix::MakeFromXZ(Forward, FVector::UpVector).Rotator();
    const FRotationMatrix Basis(Rotation);
    const FVector Right = Basis.GetUnitAxis(EAxis::Y);
    const FVector Up = Basis.GetUnitAxis(EAxis::Z);
    const double RadiusCm = bWide ? 33.0 : 120.0;
    const FVector CaptureOrigin = Center + Forward * 1.5;
    const FProcMeshSection* Section = TwinMirrorLenses[Index]->GetProcMeshSection(0);
    if (Section == nullptr)
    {
        return;
    }

    TArray<FVector> Vertices;
    TArray<FReflectionRay> Rays;
    Vertices.Reserve(Section->ProcVertexBuffer.Num());
    Rays.Reserve(Section->ProcVertexBuffer.Num());
    double Horizontal = 0.05;
    double Vertical = 0.05;
    for (const FProcMeshVertex& Vertex : Section->ProcVertexBuffer)
    {
        const FVector Point = Vertex.Position + Translation;
        const FVector Offset = FVector::VectorPlaneProject(Point - Center, OpticalAxis);
        const FVector SurfaceNormal = (OpticalAxis + Offset / RadiusCm).GetSafeNormal();
        const FVector Reflected = (Point - Eye).GetSafeNormal().MirrorByVector(SurfaceNormal);
        const double Depth = FMath::Max(0.06, FVector::DotProduct(Reflected, Forward));
        const FReflectionRay Ray{FVector::DotProduct(Reflected, Right) / Depth,
            FVector::DotProduct(Reflected, Up) / Depth};
        Vertices.Add(Vertex.Position);
        Rays.Add(Ray);
        Horizontal = FMath::Max(Horizontal, FMath::Abs(Ray.Horizontal));
        Vertical = FMath::Max(Vertical, FMath::Abs(Ray.Vertical));
    }
    Horizontal *= 1.035;
    Vertical *= 1.035;

    TArray<FVector2D> Coordinates;
    Coordinates.Reserve(Rays.Num());
    for (const FReflectionRay& Ray : Rays)
    {
        Coordinates.Emplace(0.5 + 0.5 * Ray.Horizontal / Horizontal, 0.5 - 0.5 * Ray.Vertical / Vertical);
    }
    TwinMirrorLenses[Index]->UpdateMeshSection_LinearColor(0, Vertices, {}, Coordinates, {}, {}, false);
    MirrorEyeCm[Index] = Eye;

    constexpr double NearCm = 6.0;
    USceneCaptureComponent2D* Capture = CabMirrorCaptures[Index];
    Capture->SetRelativeLocationAndRotation(CaptureOrigin, Rotation);
    Capture->FOVAngle = float(FMath::RadiansToDegrees(2.0 * FMath::Atan(FMath::Max(Horizontal, Vertical))));
    Capture->bUseCustomProjectionMatrix = true;
    Capture->CustomProjectionMatrix = FMatrix(
        FPlane(1.0 / Horizontal, 0.0, 0.0, 0.0),
        FPlane(0.0, 1.0 / Vertical, 0.0, 0.0),
        FPlane(0.0, 0.0, 0.0, 1.0),
        FPlane(0.0, 0.0, NearCm, 0.0));
#endif
}

void ATianmenGrayboxTruck::ShowCabMirrors(bool bVisible)
{
    const bool bTwin = TwinmotionBody != nullptr;
    const int32 ActiveMirrorCount = bTwin ? TwinMirrorCount : MainMirrorCount;
    for (UStaticMeshComponent* Screen : CabMirrorScreens)
    {
        Screen->SetVisibility(bVisible && !bTwin);
    }
    for (UProceduralMeshComponent* Lens : TwinMirrorLenses)
    {
        Lens->SetVisibility(bVisible && bTwin);
    }
    if (!bVisible || !FApp::CanEverRender() || CabMirrorCaptures[0]->TextureTarget != nullptr)
    {
        return;
    }

    auto* MirrorMaterial = LoadObject<UMaterialInterface>(nullptr,
        TEXT("/Game/Tianmen/Cab/M_GrayboxMirror.M_GrayboxMirror"));
    if (MirrorMaterial == nullptr)
    {
        UE_LOG(LogTemp, Error, TEXT("The cab mirror surface was not cooked."));
        return;
    }
    TArray<USceneComponent*> CabParts;
    CabRoot->GetChildrenComponents(true, CabParts);
    for (int32 Index = 0; Index < ActiveMirrorCount; ++Index)
    {
        USceneCaptureComponent2D* Capture = CabMirrorCaptures[Index];
        auto* Target = NewObject<UTextureRenderTarget2D>(Capture);
        Target->ClearColor = FLinearColor::Black;
        Target->AddressX = TA_Clamp;
        Target->AddressY = TA_Clamp;
        const int32 TargetHeight = bTwin ? (Index < MainMirrorCount ? 576 : 640) : 488;
        Target->InitCustomFormat(bTwin ? 512 : 320, TargetHeight, PF_FloatRGBA, true);
        Target->UpdateResourceImmediate(true);
        Capture->TextureTarget = Target;
        if (CabShell != nullptr)
        {
            Capture->HideComponent(CabShell);
        }
        for (USceneComponent* Child : CabParts)
        {
            if (auto* Primitive = Cast<UPrimitiveComponent>(Child))
            {
                Capture->HideComponent(Primitive);
            }
        }
        for (UProceduralMeshComponent* Lens : TwinMirrorLenses)
        {
            Capture->HideComponent(Lens);
        }
        UMeshComponent* SurfaceMesh = bTwin ? static_cast<UMeshComponent*>(TwinMirrorLenses[Index].Get())
            : static_cast<UMeshComponent*>(CabMirrorScreens[Index].Get());
        if (auto* Surface = SurfaceMesh->CreateDynamicMaterialInstance(0, MirrorMaterial))
        {
            Surface->SetTextureParameterValue(TEXT("RearImage"), Target);
            Surface->SetScalarParameterValue(TEXT("FlipHorizontal"), bTwin ? 0.0f : 1.0f);
            Surface->SetScalarParameterValue(TEXT("ChromaReduction"), bTwin ? TwinMirrorChromaReduction : 0.0);
        }
    }
}

void ATianmenGrayboxTruck::UpdateCabMirrors(double DeltaSeconds)
{
    if (CabMirrorCaptures[0]->TextureTarget == nullptr)
    {
        return;
    }
    const bool bTwin = TwinmotionBody != nullptr;
    const int32 ActiveMirrorCount = bTwin ? TwinMirrorCount : MainMirrorCount;
    const double Interval = bTwin ? MirrorUpdateSeconds : 0.085;
    CabMirrorUpdateSeconds += DeltaSeconds;
    if (CabMirrorUpdateSeconds < Interval)
    {
        return;
    }
    CabMirrorUpdateSeconds = FMath::Min(CabMirrorUpdateSeconds - Interval, Interval);
#if TIANMEN_LOCAL_LENSES
    const auto* Pilot = Cast<APlayerController>(GetController());
    const auto* Local = Pilot ? Pilot->GetLocalPlayer() : nullptr;
    FViewport* Viewport = Local && Local->ViewportClient ? Local->ViewportClient->Viewport : nullptr;
    FSceneViewProjectionData Projection;
    const bool bProjected = bTwin && Viewport && Local->GetProjectionData(Viewport, Projection)
        && FMath::IsNearlyZero(Projection.ProjectionMatrix.M[2][0])
        && FMath::IsNearlyZero(Projection.ProjectionMatrix.M[2][1]);
    for (int32 Scanned = 0; Scanned < ActiveMirrorCount; ++Scanned)
    {
        const int32 Index = CabNextMirror;
        CabNextMirror = (CabNextMirror + 1) % ActiveMirrorCount;
        if (bTwin)
        {
            if (bProjected && !TianmenMirrors::MayBeVisible(TianmenTwinLens::Meshes[Index].Vertices,
                TwinMirrorLenses[Index]->GetComponentTransform().GetRelativeTransform(Camera->GetComponentTransform()),
                Projection.ProjectionMatrix.M[0][0], Projection.ProjectionMatrix.M[1][1]))
            {
                continue;
            }
            UpdateTwinMirrorOptics(Index);
        }
        CabMirrorCaptures[Index]->CaptureSceneDeferred();
        break;
    }
#else
    CabMirrorCaptures[CabNextMirror]->CaptureSceneDeferred();
    CabNextMirror = (CabNextMirror + 1) % ActiveMirrorCount;
#endif
}
#undef TIANMEN_LOCAL_LENSES
